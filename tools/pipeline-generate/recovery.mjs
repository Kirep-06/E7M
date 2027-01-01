// node tools/pipeline-generate/recovery.mjs [--check | --write]
// 开发、调试和打包共用展开后的原生 Pipeline。
import {existsSync, readdirSync, readFileSync, writeFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {getNodeValue, parseTree, printParseErrorCode} from "jsonc-parser";

import {modules, exceptions, sceneTestExceptions} from "./recovery-rules.mjs";
import {sceneTestImport} from "./scene-tests.mjs";

const defaultNetwork = "SceneWaitNetworkExit";

function parseObject(source, name) {
    const errors = [];
    const root = parseTree(source, errors, {allowTrailingComma: true});
    if (errors.length) throw new Error(`${name}: ${printParseErrorCode(errors[0].error)} @ ${errors[0].offset}`);
    if (root?.type !== "object") throw new Error(`${name} 顶层必须是对象`);
    const keys = root.children.map((p) => p.children[0].value);
    if (new Set(keys).size !== keys.length) throw new Error(`${name} 顶层键重复`);
    return root;
}

export function checkTasks(tasks, managed = modules, exempt = exceptions) {
    const entries = new Map(
        tasks.map((task) => [
            task.name,
            task.entry,
        ]),
    );
    if (entries.size !== tasks.length) throw new Error("重复任务名");
    const declared = new Map();
    for (const [
        name,
        rule,
    ] of Object.entries(managed)) {
        for (const [
            task,
            entry,
        ] of Object.entries(rule.entries ?? {[name]: rule.entry})) {
            if (declared.has(task)) throw new Error(`重复登记任务 ${task}`);
            declared.set(task, entry);
        }
    }
    for (const [
        name,
        rule,
    ] of Object.entries(exempt)) {
        if (!rule.reason?.trim() || declared.has(name)) throw new Error(`${name} 例外缺少原因或重复登记`);
        declared.set(name, rule.entry);
    }
    for (const name of entries.keys()) {
        if (!declared.has(name)) throw new Error(`未登记任务 ${name}，请声明恢复策略或例外原因`);
    }
    for (const [
        name,
        entry,
    ] of declared) {
        if (!entry || entries.get(name) !== entry) throw new Error(`${name} 任务入口与登记不符`);
    }
}

const login = "SceneLoginRequired";
const commonPopup = "[JumpBack]SceneHandleCommonPopup";
const defaultWakeSub = "ScenePrepareHomeStart";

function resolveWakeTargets({entry, entries, wake}) {
    const entryNames = entries ? Object.values(entries) : entry ? [entry] : [];
    if (wake?.targets) return Object.entries(wake.targets);
    if (wake?.target) {
        if (entryNames.length !== 1) throw new Error("多入口模块须使用 wake.targets 分别指定目标");
        return [[entryNames[0], wake.target]];
    }
    return [];
}

function checkWakePolicy(nodes, {entry, entries, wake}) {
    const entryNames = entries ? Object.values(entries) : entry ? [entry] : [];
    if (wake?.disabled) {
        if (!wake.reason?.trim()) throw new Error(`${entryNames.join(", ")} 唤醒豁免缺少原因`);
        return;
    }
    const sub = wake?.sub ?? defaultWakeSub;
    const generated = resolveWakeTargets({entry, entries, wake});
    const protectedEntries = new Set(entryNames);
    if (generated.length) {
        for (const [entryName, target] of generated) {
            if (!entryNames.includes(entryName)) throw new Error(`唤醒生成入口未在模块登记 ${entryName}`);
            if (nodes.has(entryName)) throw new Error(`自动生成唤醒入口不得在业务文件重复定义 ${entryName}`);
            if (!nodes.has(target)) throw new Error(`唤醒目标节点不存在 ${target}`);
        }
    } else {
        const wakeNodes = wake?.nodes ?? entryNames;
        if (!wakeNodes.length) throw new Error("缺少首次唤醒入口配置");
        for (const name of wakeNodes) {
            protectedEntries.add(name);
            const node = nodes.get(name);
            if (!node) throw new Error(`唤醒节点不存在 ${name}`);
            const actualSub = node.custom_action_param?.sub;
            if (
                node.action !== "Custom" ||
                node.custom_action !== "SubTask" ||
                !Array.isArray(actualSub) ||
                actualSub.length !== 1 ||
                actualSub[0] !== sub
            ) {
                throw new Error(`${name} 首次启动入口缺少唤醒子任务 ${sub}`);
            }
        }
    }
    assertNoWakeBackrefs(nodes, protectedEntries);
}
function assertNoWakeBackrefs(nodes, protectedEntries, fileLabel = "") {
    const prefix = fileLabel ? `${fileLabel}: ` : "";
    for (const [name, node] of nodes) {
        if (protectedEntries.has(name)) continue;
        for (const field of ["next", "on_error"]) {
            for (const candidate of node[field] ?? []) {
                const raw = typeof candidate === "string" ? candidate : candidate?.name;
                const bare = raw?.replace(/^(?:\[(?:JumpBack|Anchor)\])+/, "");
                if (bare && protectedEntries.has(bare)) {
                    throw new Error(`${prefix}${name}.${field} 禁止跳回首次唤醒入口 ${bare}`);
                }
            }
        }
        if (node.anchor && typeof node.anchor === "object") {
            for (const [anchorName, target] of Object.entries(node.anchor)) {
                if (typeof target === "string" && protectedEntries.has(target)) {
                    throw new Error(`${prefix}${name}.anchor.${anchorName} 禁止指向首次唤醒入口 ${target}`);
                }
            }
        }
    }
}

export function checkNoWakeBackrefs(assets, managed = modules) {
    const protectedEntries = new Set();
    for (const rule of Object.values(managed)) {
        if (rule.wake?.disabled) continue;
        const entryNames = rule.entries ? Object.values(rule.entries) : rule.entry ? [rule.entry] : [];
        for (const name of entryNames) protectedEntries.add(name);
        for (const name of rule.wake?.nodes ?? []) protectedEntries.add(name);
    }
    const dir = new URL("resource/pipeline/", assets);
    for (const rel of readdirSync(dir, {recursive: true})) {
        const file = String(rel).replaceAll("\\", "/");
        if (!file.endsWith(".json") || file.endsWith(".generated.json")) continue;
        const root = parseObject(readFileSync(new URL(file, dir), "utf8"), file);
        const nodes = new Map(root.children.map(({children: [k, v]}) => [k.value, getNodeValue(v)]));
        assertNoWakeBackrefs(nodes, protectedEntries, file);
    }
}

export function expandModule(
    files,
    {entry, entries, wake, date, requireRelogin = false, requireWake = false, network = defaultNetwork, interrupt, popup = false, popupWait = "InCommonPopup", skip = [], stages = {}, jumpBack = []},
) {
    const nodes = new Map();
    const parsed = files.map((file) => {
        const root = parseObject(file.source, file.name);
        for (const {
            children: [
                key,
                node,
            ],
        } of root.children) {
            const name = key.value;
            if (nodes.has(name)) throw new Error(`节点名重复 ${name}`);
            if (node.type !== "object") throw new Error(`${name} 节点必须是对象`);
            const fields = node.children.map((p) => p.children[0].value);
            if (new Set(fields).size !== fields.length) throw new Error(`${name} 字段重复`);
            nodes.set(name, getNodeValue(node));
        }
        return {...file, root};
    });
    const selected = new Map();
    const dates = new Set([date]);
    for (const stage of Object.values(stages)) {
        if (stage.date !== undefined) dates.add(stage.date);
        for (const name of stage.nodes) {
            if (selected.has(name) || skip.includes(name)) throw new Error(`${name} 阶段或排除规则冲突`);
            selected.set(name, stage);
        }
    }
    const generatedEntries = new Set(resolveWakeTargets({entry, entries, wake}).map(([name]) => name));
    for (const name of [
        ...dates,
        ...skip,
        ...selected.keys(),
        ...(entries ? Object.values(entries) : entry ? [entry] : []).filter((item) => !generatedEntries.has(item)),
        ...(interrupt ? [interrupt] : []),
    ]) {
        if (!nodes.has(name)) throw new Error(`规则引用了不存在的节点 ${name}`);
    }
    if (requireWake) checkWakePolicy(nodes, {entry, entries, wake});
    // 删除阶段声明后，旧日切出口不能降级成普通候选，否则默认出口会抢在它前面。
    for (const [
        name,
        node,
    ] of nodes) {
        const recognition = node.recognition?.param ?? node;
        if (
            (recognition.all_of?.includes("InDateChange") || recognition.any_of?.includes("InDateChange")) &&
            !dates.has(name) &&
            !skip.includes(name)
        ) {
            throw new Error(`${name} 日切出口未登记，请核实阶段或显式排除`);
        }
    }
    for (const name of selected.keys()) {
        if (dates.has(name) || !nodes.get(name).next?.length) throw new Error(`${name} 不能作为阶段等待节点`);
    }
    const networks = new Set([
        defaultNetwork,
        "SceneArenaWaitNetworkExit",
        network,
    ]);
    if (!network || network.startsWith("[") || dates.has(network)) throw new Error("网络节点配置冲突");
    return parsed.map(({root, ...file}) => ({
        ...file,
        ...expandFile(file.source, root, {
            nodes,
            requireRelogin,
            dates,
            selected,
            skip,
            date,
            networks,
            network,
            interrupt,
            popup,
            popupWait,
            jumpBack,
        }),
    }));
}

function expandFile(
    source,
    root,
    {nodes, requireRelogin, dates, selected, skip, date, networks, network: networkNode, interrupt, popup, popupWait, jumpBack},
) {
    const network = "[JumpBack]" + networkNode;
    const changes = [];
    const eol = source.includes("\r\n") ? "\r\n" : "\n";
    let count = 0;
    for (const {
        children: [
            key,
            node,
        ],
    } of root.children) {
        const name = key.value;
        if (skip.includes(name) || dates.has(name) || /Relogin(?:Resume)?$/.test(name)) continue;
        const next = node.children.find((p) => p.children[0].value === "next")?.children[1];
        if (!next || (next.type === "array" && !next.children.length)) continue;
        if (next.type !== "array" || next.children.some((n) => n.type !== "string")) {
            throw new Error(`${name} 仅支持字符串数组 next，请显式排除其他写法`);
        }
        const data = nodes.get(name);
        const rule = selected.get(name);
        // 补点在进入 next 前执行，单靠等待列表无法防止下一击穿透遮挡。
        if (data.custom_action === "RepeatUntilFoundAction") {
            const stops = data.custom_action_param?.wait_nodes ?? [];
            for (const stop of [
                "InLogin",
                "InDateChange",
                ...((rule?.popup ?? popup) ? [popupWait] : []),
            ]) {
                if (!stops.includes(stop)) throw new Error(`${name} 补点停止条件缺少 ${stop}`);
            }
        }
        const target = rule?.date ?? date;
        const relogin = rule?.relogin ?? target + "Relogin";
        const candidates = data.next;
        const dedicatedTitle = candidates.includes("__EpisodeTitle") || candidates.includes("__EpisodeDefeatTitle");
        if ((requireRelogin || rule?.relogin) && !dedicatedTitle && !nodes.has(relogin)) {
            throw new Error(`${name} 缺少重登出口 ${relogin}`);
        }
        const front = [
            login,
            ...(interrupt ? [interrupt] : []),
            network,
            ...(!dedicatedTitle && nodes.has(relogin) ? [relogin] : []),
        ];
        const enabled = rule?.popup ?? popup;
        const modal = enabled ? [commonPopup] : [];
        // 保留业务已有的特殊优先级，仅在缺少时补入公共处理。
        if (Array.isArray(enabled)) {
            for (const name of enabled) {
                const item = "[JumpBack]" + name;
                if (!candidates.includes(item)) modal.push(item);
            }
        }
        const controlled = new Set([
            ...front,
            target,
            ...modal,
        ]);
        for (const key of controlled) {
            if (candidates.indexOf(key) !== candidates.lastIndexOf(key)) {
                throw new Error(`${name} 恢复候选重复或出口冲突`);
            }
        }
        const business = candidates.filter((candidate) => {
            const bare = candidate.replace(/^(?:\[(?:JumpBack|Anchor)\])+/, "");
            if (
                (networks.has(bare) ||
                    dates.has(bare) ||
                    bare === login ||
                    bare.endsWith("Relogin") ||
                    bare === interrupt ||
                    bare === "__ArenaInterrupted" ||
                    bare === "SceneHandleCommonPopup") &&
                !controlled.has(candidate)
            ) {
                throw new Error(`${name} 恢复出口或回跳方式冲突：${candidate}`);
            }
            return !controlled.has(candidate);
        });
        const offsetDate = rule?.beforeDate ? 1 : 0;
        const priority = rule?.beforePopup ?? [];
        if (
            business.length <= offsetDate ||
            (rule?.beforeDate && business[0] !== rule.beforeDate) ||
            priority.some((candidate, i) => business[offsetDate + i] !== candidate)
        ) {
            throw new Error(`${name} 缺少业务出口或锚点顺序错误`);
        }
        // 不给过渡节点凭空增加截图，也不根据 Click 等动作猜测提交后的去向。
        const first = nodes.get(business[0]);
        const direct = first && (!first.recognition || first.recognition === "DirectHit");
        const branch = business.some(
            (n) => n.startsWith("[") && !jumpBack.some((target) => n === "[JumpBack]" + target),
        );
        if (!rule && (data.action || direct || branch)) {
            throw new Error(`${name} 请确认恢复策略，归入业务阶段或显式排除`);
        }
        // 保留恢复锚点、已判战果和教学等指定的优先级。禁止修改已有候选的相对顺序。
        const expected = [
            ...front,
            ...business,
        ];
        expected.splice(front.length + offsetDate, 0, target);
        expected.splice(front.length + offsetDate + 1 + priority.length, 0, ...modal);
        count++;
        // 只插入缺少的候选。已有顺序冲突、重复或错误的恢复出口必须人工核对。
        let i = 0;
        for (const candidate of expected) {
            if (candidate === candidates[i]) {
                i++;
                continue;
            }
            if (i >= candidates.length || candidates.includes(candidate) || !controlled.has(candidate)) {
                throw new Error(`${name} 恢复候选冲突，预期 ${expected.join(", ")}`);
            }
            const offset = next.children[i].offset;
            const indent = source.slice(source.lastIndexOf("\n", offset) + 1, offset);
            const gap = /^\s*$/.test(indent) ? eol + indent : " ";
            changes.push({name, offset, text: JSON.stringify(candidate) + "," + gap});
        }
        if (i !== candidates.length) throw new Error(`${name} 恢复候选重复或出口冲突`);
    }
    // 逆序插入，保留注释、换行和其他字段，避免重排整份资源。
    for (const {offset, text} of changes.reverse()) {
        source = source.slice(0, offset) + text + source.slice(offset);
    }
    return {source, count, changed: [...new Set(changes.map((c) => c.name))]};
}

export function checkTaskImports(read) {
    const tasks = [];
    const seen = new Set();
    function loadTasks(path) {
        if (seen.has(path)) return;
        seen.add(path);
        const data = read(path);
        tasks.push(...(data.task ?? []));
        for (const child of data.import ?? []) {
            // 本地导航手测开关不应影响正式任务的完整性检查。
            if (child !== sceneTestImport) loadTasks(child);
        }
    }
    loadTasks("interface.json");
    const {EquipmentEnhance, DimensionalExploration, ...released} = modules;
    const hidden = {EquipmentEnhance: "装备自动强化", DimensionalExploration: "次元探查"};
    for (const [name, label] of Object.entries(hidden)) {
        const path = `tasks/${name}.json`;
        const rule = modules[name];
        if (seen.has(path) || tasks.some((task) => task.name === name || task.entry === rule.entry)) {
            throw new Error(`${label}暂未上线，正式任务不能注册或借用其入口`);
        }
        // 单独校验测试任务，防止其他文件代为提供入口。
        checkTasks(read(path).task, {[name]: rule}, {});
    }
    checkTasks(tasks, released);
    loadTasks(sceneTestImport);
    checkTasks(tasks, released, {...exceptions, ...sceneTestExceptions});
}

// 裁图已限定搜索范围。识别参数只在原图节点维护，避免每次识别覆盖 ROI 触发全图校验。
function explorationPatches(assets) {
    const dir = new URL("resource/pipeline/DimensionalExploration/", assets);
    const original = getNodeValue(parseObject(readFileSync(new URL("Recognition.json", dir), "utf8"), "DimensionalExploration"));
    const keys = `NodeBattle NodeElite NodeRest NodeSupply NodeEvent NodeShop NodeBoss
        ClassKnight ClassWarrior ClassSoulWeaver ClassThief Forbidden RewardEdge ShopName
        RankDigit Balance OfferCost PayCost EventConfirmFrame EventCancelFrame RestDone SupplyDone
        ShopSold ShopSoldKR BattleLootIcon BattleRankIcon`.split(/\s+/);
    const patches = {};
    for (const key of keys) {
        const {roi, ...recognition} = original["__Explore" + key];
        if (!roi) throw new Error(`__Explore${key} 缺少原图 ROI`);
        patches["__ExplorePatch" + key] = recognition;
    }
    const file = new URL("Patch.generated.json", dir);
    const source = JSON.stringify(patches, null, 4) + "\n";
    const changed = !existsSync(file) || readFileSync(file, "utf8").replaceAll("\r\n", "\n") !== source;
    return {name: "次元探查裁图", file, source, count: keys.length, changed: changed ? ["Patch.generated.json"] : []};
}

// 统一生成标准首次唤醒入口壳，业务模块只写纯业务节点，避免重复样板与漏接。
export function wakeEntries(assets, managed = modules) {
    const entries = {};
    for (const rule of Object.values(managed)) {
        if (rule.wake?.disabled) continue;
        const sub = rule.wake?.sub ?? defaultWakeSub;
        for (const [entryName, target] of resolveWakeTargets(rule)) {
            if (entries[entryName]) throw new Error(`重复生成唤醒入口 ${entryName}`);
            entries[entryName] = {
                pre_delay: 0,
                action: "Custom",
                custom_action: "SubTask",
                custom_action_param: {
                    sub: [sub],
                },
                post_delay: 0,
                rate_limit: 0,
                next: [target],
            };
        }
    }
    const file = new URL("resource/pipeline/Interface/WakeEntries.generated.json", assets);
    const source = JSON.stringify(entries, null, 4) + "\n";
    const changed = !existsSync(file) || readFileSync(file, "utf8").replaceAll("\r\n", "\n") !== source;
    return {
        name: "首次唤醒入口",
        file,
        source,
        count: Object.keys(entries).length,
        changed: changed ? ["WakeEntries.generated.json"] : [],
    };
}

function main(args) {
    if (
        args.length > 1 ||
        (args.length &&
            ![
                "--check",
                "--write",
            ].includes(args[0]))
    ) {
        throw new Error("用法：node tools/pipeline-generate/recovery.mjs [--check | --write]");
    }
    const write = args[0] === "--write";
    const assets = new URL("../../assets/", import.meta.url);
    checkTaskImports((path) => getNodeValue(parseObject(readFileSync(new URL(path, assets), "utf8"), path)));
    for (const [
        name,
        rule,
    ] of Object.entries(exceptions)) {
        if (rule.reason.startsWith("待迁移")) console.log(name, rule.reason);
    }

    // 所有文件预检完毕后才允许写入，不在检查、测试或打包时隐式改资源。
    const plans = Object.entries(modules).flatMap(
        ([
            name,
            rule,
        ]) => {
            const files = (rule.files ?? ["Flow.json"]).map((path) => {
                const file = new URL(`resource/pipeline/${name}/${path}`, assets);
                return {name: `${name}/${path}`, file, source: readFileSync(file, "utf8")};
            });
            return expandModule(files, {...rule, requireRelogin: name !== "EquipmentEnhance", requireWake: true});
        },
    );
    plans.push(explorationPatches(assets));
    plans.push(wakeEntries(assets));
    checkNoWakeBackrefs(assets);
    for (const {name, file, count, source, changed} of plans) {
        console.log(`${name} 检查 ${count} 个节点，${write ? "展开" : "待展开"} ${changed.length} 个`, ...changed);
        if (!changed.length) continue;
        if (write) writeFileSync(file, source);
        else process.exitCode = 1;
    }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    try {
        main(process.argv.slice(2));
    } catch (error) {
        console.error(error.message);
        process.exitCode = 1;
    }
}
