import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {checkTasks, expandModule} from "./recovery.mjs";
import {modules} from "./recovery-rules.mjs";

const expand = (source, rule) => expandModule([{name: "Flow.json", source}], rule)[0];

const network = "[JumpBack]SceneWaitNetworkExit";
const shop = modules.SecretShop;
const readFlow = (name) =>
    readFileSync(new URL(`../../assets/resource/pipeline/${name}/Flow.json`, import.meta.url), "utf8");

test("模板仅演示导航，首次准备不重入，网络回跳、日切回业务入口", () => {
    const read = (name) => readFileSync(new URL(`./templates/business/${name}.json`, import.meta.url), "utf8");
    const {task} = JSON.parse(read("Task"));
    const rule = {
        entry: "MailboxExampleStart",
        date: "__MailboxExampleDate",
        skip: ["MailboxExampleStart"],
        stages: {navigate: {nodes: ["MailboxExample"]}},
    };
    checkTasks(task, {MailboxExample: rule}, {});
    const flow = JSON.parse(expand(read("Flow"), rule).source);
    assert.deepEqual(flow[rule.entry].next, ["MailboxExample"]);
    assert.deepEqual(flow.MailboxExample.next, [
        network,
        rule.date,
        "__MailboxExampleReady",
    ]);
    assert.deepEqual(flow[rule.date].next, ["MailboxExample"]);
    assert.ok(JSON.parse(read("Recognition")).__MailboxExampleReady);
});

for (const [
    name,
    rule,
] of Object.entries({SecretShop: shop, ArtenaForge: modules.ArtenaForge})) {
    test(`${name} 删除网络、日切或两者后可逐字恢复，重复执行无变化`, () => {
        const original = readFlow(name);
        const dates = [
            rule.date,
            ...Object.values(rule.stages ?? {})
                .map((o) => o.date)
                .filter(Boolean),
        ];
        const {count, changed} = expand(original, rule);
        assert.deepEqual(changed, []);
        for (const remove of [
            [network],
            dates,
            [
                network,
                ...dates,
            ],
        ]) {
            const input = original.replace(/^\s*"([^"]+)",\r?\n/gm, (line, key) => (remove.includes(key) ? "" : line));
            const result = expand(input, rule);
            assert.equal(result.changed.length, count);
            assert.equal(result.source, original);
        }
    });
}

test("删除购买阶段的日切出口声明后，禁止把旧出口作为普通候选展开", () => {
    const rule = structuredClone(shop);
    delete rule.stages.purchase.date;
    assert.throws(() => expand(readFlow("SecretShop"), rule), /__SecretShopDateExitPurchase 日切出口未登记/);
});

test("新增普通等待继承默认策略，终点和注释保持不变", () => {
    const text = '{"Wait":{"next":["Done"]},/* end */"Done":{"recognition":"OCR"},"Date":{}}';
    const result = expand(text, {date: "Date"});
    assert.equal(result.source, text.replace('"Done"]', `"${network}", "Date", "Done"]`));
});

test("新动作、旧回跳冲突、重复候选和错误的购买出口均须人工确认", () => {
    const original = JSON.parse(readFlow("SecretShop"));
    const run = (node) => expand(JSON.stringify({...original, NewWait: node}), shop);
    assert.throws(() => run({action: "Click", next: ["SecretShop"]}), /恢复策略/);
    assert.throws(
        () =>
            run({
                next: [
                    "[JumpBack]" + shop.date,
                    "SecretShop",
                ],
            }),
        /冲突/,
    );
    assert.throws(
        () =>
            run({
                next: [
                    network,
                    network,
                    "SecretShop",
                ],
            }),
        /冲突/,
    );
    original.__SecretShopBookPay.next[1] = shop.date;
    assert.throws(() => expand(JSON.stringify(original), shop), /__SecretShopBookPay.*冲突/);
});

test("同一模块多文件共用日期出口，提交后即使没有动作也单独复核", () => {
    const files = [
        {name: "Flow.json", source: '{"Start":{"next":["Confirm"]},"Date":{},"AfterDate":{}}'},
        {
            name: "Claim.json",
            source: JSON.stringify({
                Confirm: {recognition: "OCR", action: "Click", next: ["Wait"]},
                Wait: {next: ["Receipt"]},
                Receipt: {recognition: "OCR"},
            }),
        },
    ];
    const rule = {
        entry: "Start",
        date: "Date",
        network: "SceneArenaWaitNetworkExit",
        stages: {
            submitted: {
                nodes: [
                    "Confirm",
                    "Wait",
                ],
                date: "AfterDate",
            },
        },
    };
    const result = expandModule(files, rule);
    const net = "[JumpBack]SceneArenaWaitNetworkExit";
    assert.deepEqual(JSON.parse(result[0].source).Start.next, [
        net,
        "Date",
        "Confirm",
    ]);
    const claim = JSON.parse(result[1].source);
    assert.deepEqual(claim.Confirm.next, [
        net,
        "AfterDate",
        "Wait",
    ]);
    assert.deepEqual(claim.Wait.next, [
        net,
        "AfterDate",
        "Receipt",
    ]);
    assert.deepEqual(
        expandModule(result, rule).map((f) => f.changed),
        [
            [],
            [],
        ],
    );
    assert.throws(() => expandModule(result, {...rule, network: undefined}), /冲突/);
    assert.throws(() => expandModule(files, {...rule, skip: ["Wait"]}), /冲突/);
    assert.throws(() => expandModule(files.slice(0, 1), rule), /不存在/);
});

test("无条件过渡不盲目插入截图等待，缺失出口和重复规则直接报错", () => {
    const source = '{"Wait":{"next":["Done"]},"Done":{},"Date":{}}';
    assert.throws(() => expand(source, {date: "Date"}), /确认恢复策略/);
    assert.equal(expand(source, {date: "Date", skip: ["Wait"]}).source, source);
    assert.throws(() => expand(source, {date: "Missing"}), /不存在/);
    assert.throws(
        () =>
            expand(source, {
                date: "Date",
                stages: {
                    a: {nodes: ["Wait"]},
                    b: {nodes: ["Wait"]},
                },
            }),
        /冲突/,
    );
});

test("从正式任务反查：新任务、借用入口、失效声明和无理由排除不能漏过", () => {
    const tasks = [{name: "Inbox", entry: "InboxStart"}];
    const managed = {Inbox: {entry: "InboxStart"}};
    checkTasks(tasks, managed, {});
    assert.throws(
        () =>
            checkTasks(
                [
                    ...tasks,
                    {name: "Other", entry: "InboxStart"},
                ],
                managed,
                {},
            ),
        /未登记任务/,
    );
    assert.throws(() => checkTasks([], managed, {}), /入口/);
    assert.throws(() => checkTasks(tasks, {}, managed), /原因/);
    assert.throws(() => checkTasks(tasks, {Inbox: {entry: "Wrong"}}, {}), /入口/);
});
