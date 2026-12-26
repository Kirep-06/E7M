import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";
import {checkTasks, expandModule} from "./recovery.mjs";
import {modules} from "./recovery-rules.mjs";
import {checkSceneTests, sceneTestImport} from "./scene-tests.mjs";

test("双端 CI 拒绝导入或直接注册公共场景测试，本地仍可显式开启导航测试", () => {
    const config = JSON.parse(readFileSync(new URL("../../assets/interface.json", import.meta.url), "utf8"));
    const imports = config.import.filter((file) => file !== sceneTestImport);
    checkSceneTests({...config, import: imports});
    for (const file of [sceneTestImport, "tasks/SceneHomeTest.json"]) {
        assert.throws(() => checkSceneTests({...config, import: [...imports, file]}), /公共场景测试/);
    }
    for (const name of ["SceneHomeTest", "SceneMailboxTest", "SceneSecretShopTest"]) {
        assert.throws(() => checkSceneTests({import: imports, task: [{name}]}), /公共场景测试/);
    }
});

const expand = (source, rule) => expandModule([{name: "Flow.json", source}], rule)[0];

const network = "[JumpBack]SceneWaitNetworkExit";
const shop = modules.SecretShop;
const readFlow = (name) =>
    readFileSync(new URL(`../../assets/resource/pipeline/${name}/Flow.json`, import.meta.url), "utf8");

test("精灵之森启动先处理遗留回执，再尝试导航，关闭次数与业务扫描共用", () => {
    const flow = JSON.parse(readFlow("Forest"));
    const start = flow[modules.Forest.entry];
    const receipts = ["__ForestClosePenguin", "__ForestCloseFlower", "__ForestCloseMola"];
    assert.equal(start.action ?? "DoNothing", "DoNothing");
    assert.deepEqual(start.next, [
        "SceneLoginRequired",
        network,
        modules.Forest.date,
        "[JumpBack]SceneHandleCommonPopup",
        ...receipts,
        "__ForestNavigate",
    ]);
    const navigate = flow.__ForestNavigate;
    assert.equal(navigate.custom_action, "SubTask");
    assert.deepEqual(navigate.custom_action_param.sub, ["SceneEnterForest"]);
    assert.deepEqual(navigate.next, ["__ForestScan"]);
    for (const name of receipts) {
        assert.ok(flow.__ForestScan.next.includes(name));
        assert.equal(flow[name].max_hit, 1);
        assert.deepEqual(flow[name].next, navigate.next);
    }
});

test("精灵之森只在页面就绪且无可用按钮和奖励回执时回厅", () => {
    const flow = JSON.parse(readFlow("Forest"));
    const recognition = JSON.parse(
        readFileSync(new URL("../../assets/resource/pipeline/Forest/Recognition.json", import.meta.url), "utf8"),
    );
    const pending = recognition.__ForestPending.any_of;
    for (const [action, ready] of [
        ["__ForestClaimPenguin", "__ForestPenguinReady"],
        ["__ForestClaimFlower", "__ForestFlowerReady"],
        ["__ForestClaimMola", "__ForestMolaReady"],
        ["__ForestCare", "__ForestCareReady"],
    ]) {
        assert.deepEqual(flow[action].all_of, [ready]);
        assert.equal(flow[action].custom_action_param.wait_node, ready);
        assert.ok(pending.includes(ready));
    }
    for (const kind of ["Penguin", "Flower", "Mola"]) {
        const title = flow[`__ForestClose${kind}`].all_of[0];
        assert.equal(recognition[title].recognition, "OCR");
        assert.ok(pending.includes(title));
    }
    assert.deepEqual(flow.__ForestFinish.all_of, [
        "InForest",
        "InBusinessInputClear",
        {
            recognition: "Custom",
            custom_recognition: "NotMatched",
            custom_recognition_param: {node: "__ForestPending"},
        },
    ]);
    assert.equal(flow.__ForestScan.next.at(-1), "__ForestFinish");
    assert.deepEqual(flow.__ForestFinish.custom_action_param.sub, ["SceneAnyEnterHome"]);
});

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
        "SceneLoginRequired",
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
    assert.equal(result.source, text.replace('"Done"]', `"SceneLoginRequired", "${network}", "Date", "Done"]`));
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
    original.__SecretShopBookPay.next[original.__SecretShopBookPay.next.indexOf(shop.stages.purchase.date)] = shop.date;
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
        "SceneLoginRequired",
        net,
        "Date",
        "Confirm",
    ]);
    const claim = JSON.parse(result[1].source);
    assert.deepEqual(claim.Confirm.next, [
        "SceneLoginRequired",
        net,
        "AfterDate",
        "Wait",
    ]);
    assert.deepEqual(claim.Wait.next, [
        "SceneLoginRequired",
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

const readPipeline = (path) => JSON.parse(readFlow(path).replace(/^\uFEFF/, ""));
const resource = (name) =>
    JSON.parse(readFileSync(new URL(`../../assets/resource/pipeline/${name}.json`, import.meta.url), "utf8"));

test("世界首领战只补点跳过，耗尽后仍等待奖励，不重进开战或跳过", () => {
    const flow = readPipeline("WorldBoss");
    const skip = flow.__WorldBossSkip;
    assert.equal(skip.custom_action, "RepeatUntilNotFoundAction");
    assert.deepEqual(skip.custom_action_param, {
        action: "Click",
        wait_node: "__WorldBossSkip",
        repeat_count: 3,
        interval_ms: 3000,
    });
    assert.ok(skip.all_of.includes("InSceneClear") && skip.all_of.includes("InBusinessInputClear"));
    assert.deepEqual(skip.next, ["__WorldBossWaitRewards"]);
    assert.deepEqual(skip.on_error, ["__WorldBossSkipExhausted"]);
    assert.deepEqual(flow.__WorldBossSkipExhausted.next, skip.next);
    const wait = flow.__WorldBossWaitRewards;
    assert.equal(flow.__WorldBossWaitBattle.timeout, 300000);
    assert.equal(wait.timeout, 300000);
    assert.ok(!wait.action && !wait.on_error && !flow.__WorldBossSkipExhausted.action);
    assert.deepEqual(wait.next, [
        "SceneLoginRequired",
        "__WorldBossInterrupted",
        "[JumpBack]__WorldBossLoading",
        "__WorldBossDate",
        "__WorldBossOpen",
    ]);
    assert.deepEqual(flow.__WorldBossWaitBattle.next, [
        ...wait.next,
        "__WorldBossSkip",
    ]);
    for (const name of [
        "__WorldBossLaunch",
        "__WorldBossOpen",
        "__WorldBossLoot",
        "__WorldBossSettle",
    ]) {
        assert.equal(flow[name].action, "Click");
        assert.equal(flow[name].repeat ?? 1, 1);
    }
});

test("竞技场双入口共用规则，确认操作只单击，失败也只等待回执", () => {
    const rule = modules.Arena;
    const flow = readPipeline("Arena");
    const tasks = Object.entries(rule.entries).map(
        ([
            name,
            entry,
        ]) => ({name, entry}),
    );
    checkTasks(tasks, {Arena: rule}, {});
    assert.throws(() => checkTasks(tasks.slice(1), {Arena: rule}, {}), /入口/);
    const prefix = [
        "SceneLoginRequired",
        rule.interrupt,
        "[JumpBack]" + rule.network,
        rule.date,
        "[JumpBack]SceneHandleCommonPopup",
    ];
    for (const name of [
        "BuyFriendship",
        "BuySky",
        "RefreshFree",
        "RefreshGold",
        "NpcStart",
        "PvpStart",
        "MissingHeroConfirm",
        "EquipConfirm",
    ]) {
        const submit = flow["__Arena" + name];
        assert.equal(submit.action, "Click");
        assert.deepEqual(flow[submit.on_error[0]].next, submit.next);
        assert.equal(submit.next.length, 1);
        const wait = flow[submit.next[0]];
        assert.deepEqual(wait.next.slice(0, 5), prefix);
        assert.ok(!wait.on_error && !wait.action);
        assert.ok(submit.anchor.ArenaPending);
    }
    const first = flow.__ArenaWaitLaunch.next;
    first.splice(1, 1);
    assert.deepEqual(JSON.parse(expand(JSON.stringify(flow), rule).source).__ArenaWaitLaunch.next.slice(0, 5), prefix);
    first.splice(2, 0, rule.interrupt);
    assert.throws(() => expand(JSON.stringify(flow), rule), /冲突/);
});

test("战前提示每次开战各确认一次，失败仍只等待回执，不影响另一类提示", () => {
    const arena = readPipeline("Arena");
    const episode = {...resource("EpisodePush/Push"), ...resource("EpisodePush/Battle")};
    for (const [
        flow,
        starts,
        waits,
        keys,
    ] of [
        [
            arena,
            [
                "__ArenaNpcStart",
                "__ArenaPvpStart",
            ],
            [
                "__ArenaWaitLaunch",
                "__ArenaWaitPurchase",
            ],
            [
                "ArenaMissingHero",
                "ArenaEquipment",
            ],
        ],
        [
            episode,
            ["EpisodeStart"],
            ["EpisodeWaitBattleResult"],
            [
                "EpisodeMissingHero",
                "EpisodeEquipment",
            ],
        ],
    ]) {
        for (const [
            index,
            key,
        ] of keys.entries()) {
            const target = flow[starts[0]].anchor[key];
            for (const start of starts) assert.equal(flow[start].anchor[key], target);
            for (const wait of waits) {
                assert.ok(flow[wait].next.includes("[Anchor]" + key));
                assert.ok(!flow[wait].next.includes(target));
                assert.equal(flow[wait].anchor?.[key], undefined);
            }
            const confirm = flow[target];
            assert.equal(confirm.all_of[0], index === 0 ? "InBattleMissingHero" : "InBattleUnequippedHero");
            assert.ok(confirm.all_of.includes("InBusinessInputClear"));
            assert.equal(confirm.action, "Click");
            assert.equal(confirm.anchor[key], "");
            assert.equal(confirm.anchor[keys[1 - index]], undefined);
            assert.deepEqual(confirm.next, [waits[0]]);
            assert.deepEqual(flow[confirm.on_error[0]].next, confirm.next);
        }
    }
});

test("主线仅连续推进跳过教学，剧情补点不重复确认，缘分只在剧情或战后处理", () => {
    const option = JSON.parse(readFileSync(new URL("../../assets/tasks/EpisodePush.json", import.meta.url), "utf8"))
        .option.EpisodeAdvance;
    const nav = resource("Interface/SceneNavigation");
    const push = resource("EpisodePush/Push");
    const battle = resource("EpisodePush/Battle");
    assert.equal(option.default_case, "No");
    assert.equal(nav.SceneSkipTutorial.enabled, false);
    for (const c of option.cases) {
        assert.equal(c.pipeline_override.SceneSkipTutorial.enabled, c.name === "Yes");
        assert.equal(c.pipeline_override.EpisodeTutorialStop.enabled, c.name === "No");
    }
    assert.ok(nav.SceneEnterEpisode.next.includes("[JumpBack]SceneSkipTutorial"));
    assert.ok(
        resource("SceneManager/SceneNavigation").__ScenePrivateOpenEpisode.custom_action_param.wait_nodes.includes(
            "InSkippableTutorial",
        ),
    );
    assert.equal(battle.EpisodeSkipStory.custom_action, "RepeatUntilNotFoundAction");
    assert.deepEqual(battle.EpisodeSkipStory.custom_action_param, {action: "Click", wait_node: "EpisodeSkipStory"});
    assert.equal(battle.EpisodeConfirmStory.action, "Click");
    assert.equal(resource("Interface/SceneRewards").SceneCloseBondUnlock.action, "Click");
    for (const key of [
        "EpisodeStoryReturn",
        "EpisodeSettlement",
    ]) {
        assert.ok(push[key].next.includes("[JumpBack]SceneCloseBondUnlock"));
    }
    assert.ok(!resource("Interface/InScene/Rewards").InCommonPopup.any_of.includes("InBondUnlock"));
});

test("主线先处理回执再单击开放通知，补点只复核各自的原弹窗", () => {
    const push = resource("EpisodePush/Push");
    const close = resource("Interface/ClosePrompt");
    assert.equal(close.SceneCloseClickNotice.action, "Click");
    assert.equal(close.SceneCloseClickNotice.next, undefined);
    for (const name of [
        "SceneCloseStoryReward",
        "SceneCloseSanctuaryHeart",
        "SceneCloseTouchFriendship",
    ]) {
        assert.equal(close[name].custom_action, "RepeatUntilNotFoundAction");
        assert.deepEqual(close[name].custom_action_param, {action: "Click", wait_node: name});
        assert.ok(push.EpisodeSettlement.next.includes("[JumpBack]" + name));
    }
    for (const stage of [
        push.EpisodeStoryReturn,
        push.EpisodeSettlement,
    ]) {
        const notice = stage.next.indexOf("[JumpBack]SceneCloseClickNotice");
        const receipt = stage.next.indexOf("[JumpBack]SceneCloseStoryReward");
        const popup = stage.next.indexOf("[JumpBack]SceneHandleCommonPopup");
        assert.ok(popup >= 0 && popup < receipt && receipt < notice && notice < stage.next.indexOf("EpisodeAdvanced"));
    }
    assert.deepEqual(push.EpisodeAdvanced.next, ["EpisodeSeek"]);
    assert.ok(!resource("Interface/InScene/Rewards").InCommonPopup.any_of.includes("InFeatureUnlockNotice"));
});

test("主线嵌套回跳优先交还日切，战败与提交后核验均不回到首击", () => {
    const rule = modules.EpisodePush;
    const files = rule.files.map((name) => ({
        name,
        source: readFileSync(new URL("../../assets/resource/pipeline/EpisodePush/" + name, import.meta.url), "utf8"),
    }));
    const all = Object.assign({}, ...files.map((f) => JSON.parse(f.source)));
    assert.ok(expandModule(files, rule).every((f) => !f.changed.length));
    for (const key of rule.stages.child.nodes) assert.ok(all[key].next.includes("__EpisodeDateUnwind"));
    assert.equal(all.__EpisodeDateUnwind.next, undefined);
    assert.equal(all.__EpisodeDateUnwind.anchor.EpisodeDatePending, "__EpisodeReconcile");
    for (const key of [
        "EpisodeSettlement",
        "EpisodeWaitBattleResult",
        "EpisodeStoryReturn",
    ]) {
        assert.equal(all[key].next[2], "[Anchor]EpisodeDatePending");
    }
    assert.deepEqual(all.EpisodeVictoryCandidate.next, [
        "SceneLoginRequired",
        "EpisodeDefeatStop",
        "EpisodeVictoryConfirmed",
        "EpisodeWaitBattleResult",
    ]);
    for (const n of [
        all.EpisodeVictoryCandidate,
        all.EpisodeVictoryConfirmed,
    ])
        assert.ok(n.all_of.includes("InBusinessInputClear"));
    assert.deepEqual(all.__EpisodeDateDefeat.next, ["FailedNode"]);
    assert.equal(all.__EpisodeReconcile.next.at(-1), "EpisodeStoryAlreadyChecked");
    assert.ok(!all.__EpisodeReconcile.next.includes("EpisodeSeek"));
    const altered = structuredClone(rule);
    delete altered.stages.defeat.date;
    assert.throws(() => expandModule(files, altered), /日切出口未登记/);
});

test("关闭前共用整项额度，首次观察不因回跳重置，弹窗未消失不放行", () => {
    const open = resource("OpenGame"),
        home = resource("SceneManager/SceneHome"),
        popup = resource("Interface/SceneRewards");
    const shop = readPipeline("SecretShop"),
        arena = readPipeline("Arena");
    const scene = resource("Interface/Scene");
    for (const key of [
        "SceneWaitLoadingExit",
        "SceneWaitBlackScreenLoadingExit",
    ]) {
        assert.deepEqual(scene[key].next.slice(0, 2), [
            "SceneLoginRequired",
            "InCommonPopup",
        ]);
    }
    assert.equal(open.__RestartClose.max_hit, 3);
    assert.equal(open.StuckRepairAction.max_hit, 1);
    assert.equal(shop.__SecretShopRestart.max_hit, 1);
    assert.ok(!shop.__SecretShopFresh.custom_action_param.nodes.includes("__RestartClose"));
    for (const node of [
        home.__ScenePrivateHomeWakeRestart,
        shop.__SecretShopRestart,
        arena.__ArenaRecover,
        open.StuckRepairAction.action.param,
    ])
        assert.equal(node.custom_action_param.sub[0], "SceneCloseForRestart");
    for (const node of [
        home.__ScenePrivateHomeTryWake,
        home.__ScenePrivateHomeWakeWait,
    ]) {
        assert.equal(node.timeout, 7000);
        assert.ok(node.next.every((k) => !k.startsWith("[JumpBack]")));
        assert.ok(node.next.includes("InCommonPopup") && node.next.includes("InSceneOverlay"));
    }
    assert.equal(home.__ScenePrivateHomeTryWake.on_error, undefined);
    assert.deepEqual(popup.SceneHandleCommonPopup.any_of, ["InCommonPopup"]);
    assert.equal(popup.SceneHandleCommonPopup.next.at(-1), "InBusinessInputClear");
    const guards = resource("Interface/InScene/Rewards");
    assert.equal(guards.InBusinessInputClear.custom_recognition_param.node, "InBusinessInputBlocked");
    assert.ok(guards.InBusinessInputBlocked.any_of.includes("InCommonPopup"));
});

test("导航补点不允许在公共弹窗、独立登录或日切期间继续", () => {
    for (const stop of [
        "InLogin",
        "InDateChange",
        "InCommonPopup",
    ]) {
        const flow = readPipeline("ArtenaForge");
        const param = flow.__ForgeOpenGate.custom_action_param;
        param.wait_nodes = param.wait_nodes.filter((x) => x !== stop);
        assert.throws(() => expand(JSON.stringify(flow), modules.ArtenaForge), new RegExp("补点停止条件缺少 " + stop));
    }
});
