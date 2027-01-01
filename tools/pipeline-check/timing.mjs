import {existsSync, readFileSync, readdirSync} from "node:fs";
import {join, resolve} from "node:path";
import {fileURLToPath} from "node:url";
import {parse} from "jsonc-parser";

const routes = new Set(["OpenGame", "OpenGameInGame", "OpenGameTitle", "OpenGameWaiting", "StartUpGameWait", "OpenGameRecheck"]);
const tabs = new Set(["__ShopEnergyOpen", "__ShopEnergyToGeneral", "__ShopEnergyToExchange"]);

export function audit(name, node, defaults) {
    const errors = [], warnings = [];
    const effective = {...defaults, ...node};
    const {pre_delay: pre, post_delay: post, rate_limit: rate} = effective;
    const next = node.next ?? [];
    if (routes.has(name) && (pre || post)) errors.push("启动分流恢复了固定延迟");
    if (tabs.has(name) && rate !== 500) errors.push("体力商店导航轮询应为 500ms");
    if (name === "__MailboxAwaitConfirm" && rate !== 200) errors.push("邮箱等待确认应为 200ms");
    if ((pre > 1000 || post > 1000) && !node.desc?.trim()) errors.push("超过 1s 的固定等待需要在 desc 中说明用途");
    if (next.length && !node.recognition && !node.action && (pre || post)) warnings.push("纯分流含固定延迟");
    if (next.length && rate === 1000 && node.rate_limit == null) warnings.push("继承 1s 轮询");
    if (next.length && rate > 0 && rate < 100) warnings.push("轮询小于 100ms");
    if (!rate && next.some(n => (typeof n === "string" ? n.replace(/^\[JumpBack\]/, "") : n.name) === name)) {
        warnings.push("零间隔自循环");
    }
    for (const key of ["pre_wait_freezes", "post_wait_freezes", "repeat_wait_freezes"]) {
        const wait = effective[key];
        const time = typeof wait === "number" ? wait : wait?.time;
        if (!(time > 0)) continue;
        if (!Number.isInteger(wait.rate_limit) || wait.rate_limit <= 0) errors.push(key + " 缺少正采样间隔");
        if (wait.timeout > 0 && wait.timeout < time) errors.push(key + " 超时短于稳定时间");
        if (wait.rate_limit > time || wait.rate_limit < 100) warnings.push(key + " 请核对采样间隔");
        if (key === "pre_wait_freezes" ? pre : key === "post_wait_freezes" && post) warnings.push(key + " 叠加固定等待");
    }
    return {errors, warnings};
}

function read(file) {
    const errors = [];
    const data = parse(readFileSync(file, "utf8"), errors, {allowTrailingComma: true});
    if (errors.length) throw new Error(file + " JSONC parse failed");
    return data;
}

export function merge(layers) {
    const nodes = new Map();
    const defaults = {};
    for (const layer of layers) {
        Object.assign(defaults, layer.defaults);
        for (const file of layer.files) {
            for (const [name, node] of Object.entries(file)) {
                if (name.startsWith("$") || !node || typeof node !== "object") continue;
                nodes.set(name, {...nodes.get(name), ...node});
            }
        }
    }
    return {nodes, defaults};
}

function check() {
    const assets = fileURLToPath(new URL("../../assets/", import.meta.url));
    const config = read(join(assets, "interface.json"));
    const cache = new Map();
    function load(path) {
        if (!cache.has(path)) {
            const root = join(assets, path);
            const dir = join(root, "pipeline");
            const base = join(root, "default_pipeline.json");
            const files = existsSync(dir) ? readdirSync(dir, {recursive: true}).filter(f => /\.jsonc?$/.test(f)).sort().map(f => read(join(dir, f))) : [];
            cache.set(path, {files, defaults: existsSync(base) ? read(base).Default : {}});
        }
        return cache.get(path);
    }
    const notes = new Map();
    for (const ctrl of config.controller) for (const resource of config.resource) {
        const {nodes, defaults} = merge([...resource.path, ...(ctrl.attach_resource_path ?? [])].map(load));
        if (!nodes.size) throw new Error("Empty pipeline " + resource.name);
        for (const [name, node] of nodes) {
            const {errors, warnings} = audit(name, node, defaults);
            for (const error of errors) {
                console.error(ctrl.name, resource.name, name, error);
                process.exitCode = 1;
            }
            for (const warning of warnings) {
                if (!notes.has(warning)) notes.set(warning, new Set());
                notes.get(warning).add(name);
            }
        }
    }
    for (const [warning, names] of notes) console.warn("WARN", warning, names.size, [...names].join(", "));
    console.log("Timing profiles checked:", config.controller.length * config.resource.length);
}

if (resolve(process.argv[1]) === fileURLToPath(import.meta.url)) check();
