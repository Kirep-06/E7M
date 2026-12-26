import {spawn} from "node:child_process";
import {appendFileSync, existsSync, readFileSync, statfsSync, writeFileSync} from "node:fs";
import {cpus, freemem, totalmem} from "node:os";
import {join} from "node:path";

const base = join(process.env.RUNNER_TEMP, "e7m-resources");
const samples = base + ".csv";
const stop = base + ".stop";

function sample() {
    // Linux 可回收的页缓存也属于可用内存。
    const available = process.platform === "linux"
        ? Number(readFileSync("/proc/meminfo", "utf8").match(/^MemAvailable:\s+(\d+)/m)[1]) * 1024
        : freemem();
    const {bsize, blocks, bavail} = statfsSync(process.cwd());
    let idle = 0;
    let total = 0;
    for (const {times} of cpus()) {
        idle += times.idle;
        total += times.user + times.nice + times.sys + times.idle + times.irq;
    }
    return [Date.now(), total, idle, totalmem() - available, (blocks - bavail) * bsize];
}

function monitor() {
    if (existsSync(stop)) return;
    appendFileSync(samples, sample().join(",") + "\n");
    setTimeout(monitor, 5000);
}

function summary() {
    writeFileSync(stop, "");
    if (!existsSync(samples)) return "未采集到运行器资源数据。";
    const rows = readFileSync(samples, "utf8").trim().split("\n").map(line => line.split(",").map(Number));
    rows.push(sample());
    let cpuPeak = 0;
    let ramPeak = 0;
    let diskPeak = 0;
    for (const [i, [, total, idle, ram, disk]] of rows.entries()) {
        ramPeak = Math.max(ramPeak, ram);
        diskPeak = Math.max(diskPeak, disk);
        if (i === 0) continue;
        const [, prevTotal, prevIdle] = rows[i - 1];
        if (total > prevTotal) cpuPeak = Math.max(cpuPeak, 1 - (idle - prevIdle) / (total - prevTotal));
    }
    const {blocks, bsize} = statfsSync(process.cwd());
    const gib = bytes => (bytes / 2 ** 30).toFixed(2) + " GiB";
    const pct = ratio => (ratio * 100).toFixed(1) + "%";
    const sizeRow = (name, peak, capacity) =>
        `| ${name} | ${pct(peak / capacity)} | ${gib(peak)} / ${gib(capacity)} | ${gib(capacity - peak)} |`;
    const seconds = Math.round((rows.at(-1)[0] - rows[0][0]) / 1000);
    const gap = rows.at(-1)[0] - rows.at(-2)[0];
    return [
        `运行器整机 · 每 5 秒采样 · 共 ${rows.length} 次 · ${seconds} 秒 · CPU 为采样间隔内的平均占用率峰值`,
        "",
        "| 资源 | 占用峰值 | 峰值用量 / 总量 | 最低可用 |",
        "| --- | ---: | ---: | ---: |",
        `| CPU | ${pct(cpuPeak)} | ${cpus().length} 个逻辑核 | — |`,
        sizeRow("内存", ramPeak, totalmem()),
        sizeRow("工作区磁盘", diskPeak, blocks * bsize),
        "",
        gap > 15000 ? "⚠️ 采样提前中断，峰值可能偏低。" : "",
    ].join("\n");
}

switch (process.argv[2]) {
    case "start":
        spawn(process.execPath, [process.argv[1], "monitor"], {
            detached: true,
            stdio: "ignore",
            windowsHide: true,
        }).unref();
        break;
    case "monitor":
        monitor();
        break;
    case "summary":
        appendFileSync(process.env.GITHUB_STEP_SUMMARY, `### ${process.argv[3]} 资源占用\n\n${summary()}\n`);
        break;
    default:
        throw new Error("Expected start, monitor or summary");
}
