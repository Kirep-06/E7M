import assert from "node:assert/strict";
import {readdirSync, readFileSync} from "node:fs";
import test from "node:test";
import {parse} from "jsonc-parser";
import {checkNoWakeBackrefs, checkTaskImports, checkTasks, expandModule, wakeEntries} from "./recovery.mjs";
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

test("铁匠之路必须正式导入，装备自动强化和次元探查只做独立回归，导航手测开关不放宽校验", () => {
    const read = (path) => JSON.parse(readFileSync(new URL(`../../assets/${path}`, import.meta.url), "utf8"));
    const config = read("interface.json");
    const verify = (path, value) =>
        checkTaskImports((file) => (file === "interface.json" ? config : file === path ? value : read(file)));
    config.import = config.import.filter((file) => file !== sceneTestImport);
    verify();
    config.import.push(sceneTestImport);
    verify();
    assert.throws(() => verify("tasks/Mailbox.json", {task: []}), /MailboxClaimAll/);
    assert.throws(() => verify("tasks/ArtenaForge.json", {task: []}), /ArtenaForge/);
    for (const [name, label] of [["EquipmentEnhance", /装备自动强化/], ["DimensionalExploration", /次元探查/]]) {
        const path = `tasks/${name}.json`;
        assert.throws(() => verify(path, {task: [{name, entry: "Wrong"}]}), /入口/);
        assert.throws(() => verify("tasks/Mailbox.json", {import: [path]}), label);
        config.import.push(path);
        assert.throws(() => verify(path, {task: []}), label);
        config.import.pop();
        config.task.push({name: "Other", entry: modules[name].entry});
        assert.throws(() => verify(), label);
        config.task.pop();
        config.task.push({name, entry: "Other"});
        assert.throws(() => verify(), label);
        config.task.pop();
    }
});

const expand = (source, rule) => expandModule([{name: "Flow.json", source}], rule)[0];

const network = "[JumpBack]SceneWaitNetworkExit";
const shop = modules.SecretShop;

test("正式业务入口统一受首次唤醒规则约束，生成壳与内部重入隔离", () => {
    const wakeFile = resource("Interface/WakeEntries.generated");
    assert.deepEqual(Object.keys(wakeFile).sort(), [
        "DailyFreeSummon",
        "ForestStart",
        "MailboxClaimAll",
        "ShopEnergy",
        "WorldBossStart",
    ]);
    for (const [entry, target] of [
        ["WorldBossStart", "WorldBoss"],
        ["DailyFreeSummon", "__SummonStart"],
        ["MailboxClaimAll", "__MailboxStart"],
        ["ForestStart", "__ForestStart"],
        ["ShopEnergy", "__ShopEnergyStart"],
    ]) {
        assert.deepEqual(wakeFile[entry], {
            pre_delay: 0,
            action: "Custom",
            custom_action: "SubTask",
            custom_action_param: {sub: ["ScenePrepareHomeStart"]},
            post_delay: 0,
            rate_limit: 0,
            next: [target],
        });
    }
    const homeKnown = resource("SceneManager/SceneHome").__ScenePrivateHomeStartKnown.any_of;
    for (const scene of ["InShop", "InGuild", "InWorldBossTitle", "__ScenePrivateSummonTitle", "__ScenePrivateForestTitle"]) {
        assert.ok(homeKnown.includes(scene), scene);
    }
    const assets = new URL("../../assets/", import.meta.url);
    assert.deepEqual(wakeEntries(assets).changed, []);
    checkNoWakeBackrefs(assets);
    // 缺唤醒子任务、内部回跳唤醒入口、无原因豁免均报错。
    const base = {
        DemoStart: {next: ["DemoBody"]},
        DemoBody: {next: ["__DemoDate", "DemoDone"]},
        __DemoDate: {next: ["DemoBody"]},
        DemoDone: {},
    };
    assert.throws(
        () => expand(JSON.stringify(base), {entry: "DemoStart", date: "__DemoDate", skip: ["DemoStart"], requireWake: true}),
        /缺少唤醒子任务/,
    );
    assert.throws(
        () =>
            expand(JSON.stringify(base), {
                entry: "DemoStart",
                date: "__DemoDate",
                skip: ["DemoStart"],
                wake: {disabled: true},
                requireWake: true,
            }),
        /唤醒豁免缺少原因/,
    );
    const badBack = {
        DemoBody: {next: ["__DemoDate", "DemoDone"]},
        __DemoDate: {next: ["DemoStart"]},
        DemoDone: {},
    };
    assert.throws(
        () =>
            expand(JSON.stringify(badBack), {
                entry: "DemoStart",
                date: "__DemoDate",
                wake: {target: "DemoBody"},
                requireWake: true,
            }),
        /禁止跳回首次唤醒入口/,
    );
});

test("正式模块的重登出口必须存在，删掉候选可重新生成，未导入的装备强化保持原样", () => {
    const flow = readPipeline("SecretShop");
    const title = shop.date + "Relogin";
    const rule = {...shop, requireRelogin: true};
    const original = flow.SecretShop.next;
    flow.SecretShop.next = original.filter((candidate) => candidate !== title);
    assert.deepEqual(JSON.parse(expand(JSON.stringify(flow), rule).source).SecretShop.next, original);
    delete flow[title];
    assert.throws(() => expand(JSON.stringify(flow), rule), /缺少重登出口/);
    assert.doesNotMatch(readFlow("EquipmentEnhance"), /BusinessRelogin/);
});
const readFlow = (name) =>
    readFileSync(new URL(`../../assets/resource/pipeline/${name}/Flow.json`, import.meta.url), "utf8");
const resource = (name) =>
    JSON.parse(readFileSync(new URL(`../../assets/resource/pipeline/${name}.json`, import.meta.url), "utf8"));

const business = custom_recognition => ({recognition: "Custom", custom_recognition});
const businessWait = (date) => ["SceneLoginRequired", network, date + "Relogin", date, "[JumpBack]SceneHandleCommonPopup"];

// 风险按业务用途声明，单击与可补点操作分别保留各自的次数和回执约束。
const repeatRisks = {
    "SceneManager/SceneNetwork": { normal: ["__ScenePrivateRetry"], irreversible: ["__ScenePrivateDisconnectClose"]},
    "SceneManager/SceneCommon": { normal: ["__ScenePrivateCancelExit", "__ScenePrivateGrowthExit", "__ScenePrivateForestExit", "__ScenePrivateMailboxExit", "__ScenePrivateBuffEffectsClose", "__ScenePrivateFriendshipArrivalClose"]},
    "Interface/SceneRewards": { normal: ["SceneCloseAccountRankUp", "SceneCloseRewardPopup", "SceneCloseBondUnlock"]},
    "Interface/SceneNavigation": { irreversible: ["SceneSkipTutorial"]},
    "OpenGame": { irreversible: ["OpenGamePatchDownload"]},
    "DimensionalExploration/Battle": {
        irreversible: ["__ExploreBeginBattle", "__ExploreSkipStory", "__ExploreConfirmStory"],
        normal: ["__ExploreAuto"],
    },
    "DimensionalExploration/Event": {
        irreversible: ["__ExploreChooseEvent", "__ExploreNarration", "__ExploreExecuteDeparture", "__ExploreConfirmDeparture", "__ExploreConsume"],
        normal: ["__ExploreCancelWarning"],
        selection: ["__ExplorePickDeparture", "__ExploreFill"],
    },
    "DimensionalExploration/Map": {
        map: ["__ExploreMap", "__ExploreResumeMap"],
        irreversible: ["__ExploreEnterBattle", "__ExploreEnterElite", "__ExploreEnterBoss", "__ExploreEnterRest", "__ExploreEnterSupply", "__ExploreEnterEvent", "__ExploreEnterShop"],
    },
    "DimensionalExploration/Recruit": {
        irreversible: ["__ExploreStart", "__ExploreAgain", "__ExploreChooseTheme", "__ExploreHire", "__ExploreFallback", "__ExploreCostReturn", "__ExploreJoin"],
        selection: ["__ExploreContractCard", "__ExploreOpenSlot", "__ExploreSelectElement", "__ExplorePickHero"],
        normal: ["__ExploreFilterList", "__ExploreCloseFilter"],
    },
    "DimensionalExploration/Rewards": {
        irreversible: ["__ExploreRestRank", "__ExplorePromote", "__ExploreCompletedRank", "__ExploreLeaveRest", "__ExploreConfirmSupply", "__ExploreTakeLoot", "__ExploreBattleLoot", "__ExploreBattleRank", "__ExploreContinueBattle", "__ExploreSkipTicket", "__ExploreDiscard", "__ExploreEventRank", "__ExploreAfterRank"],
        selection: ["__ExplorePickRank", "__ExplorePickLoot"],
        normal: ["__ExploreCloseRank", "__ExploreCancelSupply", "__ExploreSupplyLoot", "__ExploreSupplyPopup", "__ExploreLeaveSupply", "__ExploreCloseLoot", "__ExploreCloseLevel"],
    },
    "DimensionalExploration/Settlement": {
        irreversible: ["__ExploreDefeat", "__ExploreScore"],
    },
    "DimensionalExploration/Shop": {
        normal: ["__ExploreCancelPurchase"],
        selection: ["__ExploreOpenOffer"],
        irreversible: ["__ExploreBuy", "__ExploreClosePurchase", "__ExploreExitBought", "__ExploreExitShop", "__ExploreConfirmExit"],
    },
    "DimensionalExploration/Lobby": {
        normal: ["__ExploreOpenBattle", "__ExploreOpenPortal", "__ExploreResumeRun", "__ExploreOpenStages", "__ExploreScrollStages"],
        selection: ["__ExploreOpenCard", "__ExplorePickFirst", "__ExploreConfirmStage"],
    },
    "ArtenaForge/Flow": {
        irreversible: ["__ForgeSell", "__ForgeUpgrade", "__ForgeStartBattle", "__ForgeWin", "__ForgeLoss"],
        normal: [
            "__ForgeOpenFull", "__ForgeOpenBox", "__ForgeUnderLimit", "__ForgeOpenSkills",
            "__ForgeFinishSkills", "__ForgeCloseSkills", "__ForgeOpenGate", "__ForgeLeaveGate",
        ],
    },
    "Interface/ClosePrompt": {normal: ["SceneCloseTouchFriendship", "SceneCloseStoryReward"], irreversible: ["SceneAdvanceKromcruz", "SceneConfirmKromcruz"]},
    "Interface/Scene": {normal: ["SceneCloseStartupNotice"]},
    "Interface/SceneForge": {normal: ["ForgeCloseLevel"]},
    "Interface/SceneGuild": {normal: ["SceneCloseGuildSupportReceipt", "SceneCloseGuildSignInReceipt"]},
    "SceneManager/SceneArena": {
        selection: ["__ScenePrivateArenaWeeklySelect"],
        irreversible: ["__ScenePrivateArenaWeeklyClaim"],
        normal: ["__ScenePrivateArenaReturnToList",
            "__ScenePrivateArenaOpen", "__ScenePrivateEnterNormal", "__ScenePrivateArenaRankClose",
            "__ScenePrivateArenaSelectNpc", "__ScenePrivateArenaSelectPvp", "__ScenePrivateArenaHallClose",
        ],
    },
    "SceneManager/SceneForge": {normal: ["__ScenePrivateOpenForge"]},
    "SceneManager/SceneGuild": {normal: ["__ScenePrivateGuildMenu", "__ScenePrivateOpenGuild", "__ScenePrivateGuildEntryClose", "__ScenePrivateOpenWorldBoss"]},
    "SceneManager/SceneLogin": {
        normal: ["__ScenePrivateCloseEventPopup", "__ScenePrivatePackClose", "__ScenePrivateDateClose"],
        irreversible: ["__ScenePrivateSignInConfirm", "__ScenePrivateLoginSignInConfirm"],
    },
    "SceneManager/SceneNavigation": {
        normal: [
            "__ScenePrivateOpenMailbox", "__ScenePrivateOpenSecretShop", "__ScenePrivateShopOpenMailbox",
            "__ScenePrivateOpenEpisode", "__ScenePrivateOpenSummon",
        ],
    },
    "SceneManager/SceneSanctuary": {normal: ["__ScenePrivateOpenSanctuary", "__ScenePrivateOpenForest"]},
    "WorldBoss/Flow": {
        normal: ["__WorldBossExit"],
        selection: ["__WorldBossChooseTwo", "__WorldBossChooseOne", "__WorldBossCompose", "__WorldBossConfigure"],
        irreversible: ["__WorldBossLaunch", "__WorldBossSkip", "__WorldBossOpen", "__WorldBossLoot", "__WorldBossSettle"],
    },
    "Arena/Flow": {
        normal: [
            "__ArenaDisableQuick", "__ArenaEnableAuto", "__ArenaCancelRefresh",
            "__ArenaCancelFlags", "__ArenaBackFromTeam",
            "__ArenaPromotionReward", "__ArenaPromotionConfirm",
        ],
        selection: [
            "__ArenaFirst", "__ArenaSecond", "__ArenaThird", "__ArenaSelectSky",
            "__ArenaNpcPick", "__ArenaNpcChallenge", "__ArenaCheckFirst",
            "__ArenaCheckSecond", "__ArenaCheckThird", "__ArenaRefresh",
        ],
        irreversible: [
            "__ArenaQuickWon", "__ArenaWon", "__ArenaLost", "__ArenaNpcStart", "__ArenaPvpStart",
            "__ArenaMissingHeroConfirm", "__ArenaEquipConfirm", "__ArenaRefreshFree",
            "__ArenaRefreshGold", "__ArenaBuyFriendship", "__ArenaBuySky",
        ],
    },
    "EpisodePush/Battle": {
        normal: ["EpisodeReturnHome"],
        irreversible: ["EpisodeVideoHold", "EpisodeConfirmStory", "EpisodeSkipStory", "EpisodeDismissGold"],
    },
    "EpisodePush/Settlement": {
        normal: ["EpisodeCancelSupporter"],
        irreversible: ["EpisodeConfirmMvp", "EpisodeConfirmJoin", "EpisodeDismissVictory"],
    },
    "EpisodePush/Settings": {normal: ["EpisodeSetSpeed", "EpisodeSetAuto"]},
    "EpisodePush/Push": {selection: ["EpisodePrepare", "EpisodeContinueSupport"], irreversible: [
        "EpisodeReadStory", "EpisodeStart", "EpisodeConfirmMissingHero", "EpisodeConfirmEquipment", "EpisodeAcceptWarning",
    ]},
    "Forest/Flow": {
        normal: ["__ForestClosePenguin", "__ForestCloseFlower", "__ForestCloseMola"],
        irreversible: [
            "__ForestClaimPenguin", "__ForestClaimFlower", "__ForestClaimMola",
            "__ForestCareFrom0", "__ForestCareFrom1", "__ForestCareFrom2",
        ],
    },
    "DailyFreeSummon/Flow": {
        selection: ["__SummonChoose"], normal: ["__SummonScroll", "__SummonDismissVoice", "__SummonReturn"], irreversible: ["__SummonDraw"],
    },
    "Mailbox/Flow": {normal: ["__MailboxClose"], irreversible: ["__MailboxClaim", "__MailboxConfirm"]},
    "ShopEnergy/Flow": {
        selection: [
            "__ShopEnergyFriendship", "__ShopEnergyOpenOne", "__ShopEnergyOpenTwo",
            "__ShopEnergyOpenThree", "__ShopEnergyPlus", "__ShopEnergyMax",
        ],
        normal: ["__ShopEnergyOpen", "__ShopEnergyToGeneral", "__ShopEnergyToExchange", "__ShopEnergyCloseReward"],
        irreversible: [
            "__ShopEnergyFree", "__ShopEnergyBuyFriendship", "__ShopEnergyBuySingle",
            "__ShopEnergyBuyOne", "__ShopEnergyBuyTwo", "__ShopEnergyBuyMax",
        ],
    },
    "SecretShop/Flow": {
        normal: ["__SecretShopOpenRefresh", "__SecretShopAlign", "__SecretShopShowRed"],
        selection: ["__SecretShopBookBuy", "__SecretShopMedalBuy", "__SecretShopPointsBuy"],
        irreversible: ["__SecretShopBookPay", "__SecretShopMedalPay", "__SecretShopPointsPay", "__SecretShopConfirmRefresh"],
    },
};

const repeatActions = ["RepeatUntilFoundAction", "RepeatUntilNotFoundAction"];
const riskLevels = ["map", "normal", "selection", "irreversible"];
const riskByNode = new Map();
for (const [file, groups] of Object.entries(repeatRisks)) {
    const expected = {};
    for (const [risk, names] of Object.entries(groups)) {
        for (const name of names) {
            assert.ok(!riskByNode.has(name), name);
            riskByNode.set(name, risk);
            expected[name] = risk;
        }
    }
    test(`${file} 的 Repeat 操作逐项声明位置风险`, () => {
        const actual = {};
        for (const [name, node] of Object.entries(resource(file))) {
            const params = node.custom_action_param;
            assert.equal(node.position_risk, undefined, name);
            if (repeatActions.includes(node.custom_action)) {
                assert.equal(node.action, "Custom", name);
                assert.ok(riskLevels.includes(params?.position_risk), name);
                actual[name] = params.position_risk;
            } else {
                assert.equal(params?.position_risk, undefined, name);
            }
        }
        assert.deepEqual(actual, expected);
    });
}

function riskParam(name) {
    assert.ok(riskByNode.has(name), name);
    return {position_risk: riskByNode.get(name)};
}

// Native routing owns common foregrounds. A composite must not rely on a
// referenced node's inverse, which only applies during candidate selection.
function checkNativeRouting(nodes) {
    assert.deepEqual(nodes.get("__ScenePrivateNetworkVisible").any_of, ["InNetworkDiamond", "InNetworkPrompt"]);
    assert.deepEqual(nodes.get("InBusinessInputBlocked").any_of, ["InCommonPopup", "InLogin", "InDateChange", "InNetworkDiamond", "InNetworkPrompt"]);
    function check(node, name) {
        for (const child of [...(node.all_of ?? []), ...(node.any_of ?? [])]) {
            if (typeof child === "string") assert.ok(!nodes.get(child)?.inverse, name + " -> " + child);
            else check(child, name);
        }
    }
    for (const [name, node] of nodes) check(node, name);
}

test("新增 Pipeline 和平台覆盖不得绕过 Repeat 清单，前置复核只能指向只读来源", () => {
    assert.equal(riskByNode.size, 232);
    const assets = new URL("../../assets/", import.meta.url);
    const base = new Map();
    const registered = new Set(Object.keys(repeatRisks).map((file) => `resource/pipeline/${file}.json`));
    for (const path of readdirSync(assets, {recursive: true})) {
        const file = path.replaceAll("\\", "/");
        if (!file.includes("/pipeline/") || !/\.jsonc?$/i.test(file)) continue;
        const source = readFileSync(new URL(file, assets), "utf8");
        const errors = [];
        const nodes = parse(source.replace(/^\uFEFF/, ""), errors, {allowTrailingComma: true});
        assert.deepEqual(errors, [], file);
        for (const [name, node] of Object.entries(nodes)) {
            if (file.startsWith("resource/pipeline/")) base.set(name, node);
            if (registered.has(file)) continue;
            const key = `${file}:${name}`;
            if (riskByNode.has(name)) {
                for (const field of ["action", "custom_action", "custom_action_param", "repeat"]) {
                    assert.equal(node[field], undefined, `${key}.${field}`);
                }
            }
            assert.ok(!repeatActions.includes(node.custom_action), key);
            assert.equal(node.position_risk, undefined, key);
            assert.equal(node.custom_action_param?.position_risk, undefined, key);
        }
    }
    checkNativeRouting(base);
    for (const page of ["ArenaList", "Mailbox", "SecretShop", "Forge", "Guild", "Episode",
        "Sanctuary", "Forest", "Summon", "WorldBoss"]) {
        checkRoundSource(base.get("__ScenePrivate" + page + "Reached"), "In" + page);
    }
    const sceneTargets = new Map([
        ...["__ScenePrivateArenaReturnToList","__ScenePrivateBuffEffectsClose", "__ScenePrivateForestExit",
            "__ScenePrivateFriendshipArrivalClose", "__ScenePrivateGrowthExit", "__ScenePrivateLoginContinue",
            "__ScenePrivateMailboxExit", "__ScenePrivateRetry", "SceneCloseAccountRankUp", "SceneCloseBondUnlock",
            "SceneCloseRewardPopup"].map(name => [name, "normal"]),
        ...["__ScenePrivateDisconnectClose", "OpenGamePatchDownload", "SceneSkipTutorial"].map(name => [name, "irreversible"]),
    ]);
    for (const [file, groups] of Object.entries(repeatRisks)) {
        if (!/^(Interface|SceneManager)\//.test(file)) continue;
        for (const name of Object.values(groups).flat()) sceneTargets.set(name, riskByNode.get(name));
    }
    sceneTargets.set("__ScenePrivateAnyExit", "normal");
    assert.equal(sceneTargets.size, 49);
    for (const [name, position_risk] of sceneTargets) {
        const target = base.get(name);
        checkRoundSource(target, (name.endsWith("Kromcruz") ? "__" : "") + name + "Source");
        if (riskByNode.has(name)) assert.equal(target.custom_action_param.position_risk, position_risk);
        assert.deepEqual(target.pre_wait_freezes, base.get(target.all_of[0]).pre_wait_freezes, name);
    }
    for (const suffix of ["LoginContinueGone", "PromptGone", "MailboxViaHome", "SecretShopViaHome",
        "SanctuaryViaHome", "ArenaViaHome", "SummonViaHome", "ForestViaSanctuary"]) {
        const name = "__ScenePrivate" + suffix;
        checkInverse(base.get(name), name + "Source");
        assert.equal(base.get(name + "Source").inverse ?? false, false, name);
    }
    function checkSource(node, name) {
        assert.notEqual(node.custom_recognition, "VerifyTarget", name);
        assert.notEqual(node.custom_recognition, "VerifyRound", name);
        for (const child of [...(node.all_of ?? []), ...(node.any_of ?? [])]) {
            if (typeof child === "object") checkSource(child, name);
        }
    }
    for (const [name, node] of base) {
        checkSource(node, name);
        for (const source of node.all_of ?? []) {
            if (typeof source !== "string" || !source.endsWith("Source")) continue;
            assert.ok(base.has(source), source);
            for (const field of ["action", "custom_action", "anchor", "next", "on_error"]) {
                assert.equal(base.get(source)[field], undefined, source + "." + field);
            }
        }
    }
});

const schema = (file) => JSON.parse(readFileSync(new URL(`../schema/${file}.schema.json`, import.meta.url), "utf8"));

test("原生识别资源不再声明统一复核组件", () => {
    const recognition = schema("custom.recognition");
    for (const name of ["VerifyTarget", "VerifyRound"]) {
        assert.ok(!recognition.properties.custom_recognition.enum.includes(name), name);
        assert.ok(!recognition.allOf.some(item => item.if?.properties?.custom_recognition?.const === name));
    }
});

test("两种 Repeat 参数均须显式指定四档之一", () => {
    const actions = schema("custom.action");
    const defs = schema("components/repeat_action").$defs;
    const common = defs.CommonRepeatParam;
    assert.ok(common.required.includes("position_risk"));
    assert.deepEqual(common.properties.position_risk.enum, riskLevels);
    assert.equal(common.properties.position_risk.default, undefined);
    for (const action of repeatActions) {
        assert.ok(actions.properties.custom_action.enum.includes(action));
        const rule = actions.allOf.find((item) => item.if?.properties?.custom_action?.const === action);
        assert.ok(rule.then.required.includes("custom_action_param"));
        const param = action.replace(/Action$/, "Param");
        assert.equal(rule.then.properties.custom_action_param.$ref, `./components/repeat_action.schema.json#/$defs/${param}`);
        const parts = defs[param].allOf;
        assert.ok(parts.some((part) => part.$ref === "#/$defs/CommonRepeatParam"));
        assert.ok(parts.some((part) => part.additionalProperties === false && part.properties.position_risk === true));
    }
});

function checkUnconfirmedDate(node) {
    assert.deepEqual(node.all_of, ["InDateChange"]);
    assert.equal(node.custom_action, "SubTask");
    assert.deepEqual(node.custom_action_param.sub, ["SceneWaitDateHome"]);
    assert.deepEqual(node.next, ["FailedNode"]);
    assert.equal(node.on_error, undefined);
}

function verifiedSubmit(node, name, policy = {}) {
    assert.equal(node.action, "Custom", name);
    assert.equal(node.custom_action, "RepeatUntilNotFoundAction", name);
    assert.deepEqual(node.custom_action_param, {action: "Click", wait_node: name, retry_node: name, ...riskParam(name), ...policy}, name);
    assert.equal(node.repeat ?? 1, 1, name);
    assert.equal(node.on_error, undefined, name);
}

function checkRepeat(node, name, wait, source = name, box = 0, after, peer, resume) {
    const found = Array.isArray(wait);
    assert.equal(node.action, "Custom", name);
    assert.equal(node.custom_action, found ? "RepeatUntilFoundAction" : "RepeatUntilNotFoundAction", name);
    assert.equal(node.box_index ?? 0, box, name);
    assert.equal(node.repeat ?? 1, 1, name);
    const result = found ? {wait_nodes: wait, interval_ms: 6000} : {wait_node: wait};
    if (["__ScenePrivateArenaOpen", "__ScenePrivateEnterNormal", "__ScenePrivateArenaSelectNpc",
        "__ScenePrivateArenaSelectPvp", "__ShopEnergyOpen", "__ShopEnergyToGeneral", "__ShopEnergyToExchange"].includes(name)) {
        result.fast_first_poll = true;
    }
    if (name === "__WorldBossConfigure") delete result.interval_ms;
    if (name.startsWith("__ArenaRefresh")) result.repeat_count = 1;
    const policy = source === null ? {repeat_count: 1} : {retry_node: source};
    if (after !== undefined) policy.input_after = after;
    if (peer !== undefined) policy.input_peer = peer;
    if (resume !== undefined) policy.input_resume = resume;
    assert.deepEqual(node.custom_action_param, {action: "Click", ...result, ...policy, ...riskParam(name)}, name);
}

const homeSuccess = "__ScenePrivateAnyEnterHomeSuccess";

function checkSceneInput(node, mode, after, waitNode) {
    if (mode === "back") {
        checkRoundSource(node, "__ScenePrivateAnyExitSource");
    }
    assert.equal(node.action, "Custom");
    if (mode === "click" || mode === "center") {
        const name = node.all_of[0].slice(0, -6);
        assert.equal(node.custom_action, "RepeatUntilNotFoundAction");
        assert.deepEqual(node.custom_action_param, {
            action: "Click", position_risk: riskByNode.get(name), wait_node: waitNode ?? name, retry_node: name, input_after: after,
            ...(mode === "center" ? {action_param: {target_method: "Center"}} : {}),
        });
        assert.equal(node.repeat ?? 1, 1);
        return;
    }
    assert.equal(node.custom_action, "SceneInput");
    assert.deepEqual(node.custom_action_param, {mode, input_after: after});
    assert.equal(node.repeat ?? 1, 1);
    assert.equal(node.on_error, undefined);
}

function checkResultRoute(flow, action, recheck, wait, timeout = ["SceneWaitForReceipt"]) {
    assert.deepEqual(flow[action].next, action === "__MailboxClose" ? ["SceneOperationHome", wait] : [wait], action);
    assert.deepEqual(flow[action].on_error, [recheck], action);
    assert.deepEqual(flow[recheck], {pre_delay: 0, post_delay: 0, rate_limit: 0, next: [wait]}, recheck);
    assert.equal(flow[wait].action, undefined, wait);
    assert.deepEqual(flow[wait].on_error, timeout, wait);
}

function checkInverse(node, source) {
    assert.equal(node.recognition, "And");
    assert.deepEqual(node.all_of, [source]);
    assert.equal(node.inverse, true);
}

function checkRoundSource(node, source) {
    assert.equal(node.recognition, "And");
    assert.deepEqual(node.all_of, [source]);
    assert.equal(node.box_index ?? 0, 0);
    assert.equal(node.inverse ?? false, false);
}

test("日常点击沿用原识别来源，姓名及调量另绑定本笔来源", () => {
    const bindings = {
        __SummonDismissVoice: "SummonSameHero", __SummonReturn: "SummonSameResult",
        __ShopEnergyBuyTwo: "ShopEnergyAfterPlus", __ShopEnergyBuyMax: "ShopEnergyAfterMax",
    };
    for (const module of ["Mailbox", "DailyFreeSummon", "ShopEnergy", "SecretShop", "Forest"]) {
        const file = module + "/Flow";
        const flow = resource(file);
        const sources = resource(file + "Sources");
        const expected = [];
        for (const [risk, names] of Object.entries(repeatRisks[file])) {
            for (const name of names) {
                const node = flow[name];
                if (node.custom_action_param?.action === "Swipe") continue;
                expected.push(name);
                const source = name + "Source";
                const bound = bindings[name];
                assert.equal(node.action, "Custom", name);
                assert.equal(node.repeat ?? 1, 1, name);
                if (module === "SecretShop" || ["__ShopEnergyPlus", "__ShopEnergyMax"].includes(name)) {
                    assert.deepEqual(node.all_of, sources[source].all_of);
                    assert.equal(node.box_index, sources[source].box_index);
                } else {
                    checkRoundSource(node, bound ? name + "Bound" : source);
                }
                assert.ok(sources[source], source);
                if (bound) {
                    const check = sources[name + "Bound"];
                    assert.equal(check.recognition, "And");
                    assert.deepEqual(check.all_of, [source, {recognition: "Custom", custom_recognition: bound}]);
                    assert.equal(check.box_index ?? 0, 0);
                }
            }
        }
        assert.deepEqual(Object.keys(flow).filter(k => flow[k].custom_action_param?.action === "Click").sort(), expected.sort());
    }
    const summon = resource("DailyFreeSummon/FlowSources");
    assert.deepEqual(summon.__SummonDismissVoiceSource.all_of, ["__SummonVoice", "__SummonHero", "__SummonName"]);
    assert.deepEqual(summon.__SummonReturnSource.all_of, ["__SummonBack", "__SummonResult", "__SummonName"]);
    const mail = resource("Mailbox/FlowSources");
    assert.deepEqual(mail.__MailboxClaimSource.all_of, ["__MailboxClaimText", "__MailboxClaimLit", "InMailbox"]);
    assert.deepEqual(mail.__MailboxConfirmSource.all_of, ["__MailboxConfirmButton", "__MailboxQuestion"]);
    assert.deepEqual(mail.__MailboxCloseSource.all_of, ["SceneDialogClickToClose", "__MailboxReceipt"]);
});

test("日常后继使用首项判据框，保留正向判断", () => {
    const gates = {
        Forest: ["Care", "CareResume", "Finish", "MolaResting"],
        Mailbox: ["Settled"],
        SecretShop: ["Finish", "MarkRed", "Refresh", "StopRed"],
        ShopEnergy: [
            "ConquestSold", "FriendshipSold", "FreeSold", "FreeUnavailable", "FindFriendship",
            "MissingEntrance", "MissingGeneral", "MissingExchange", "MissingFree", "MissingFriendship", "MissingConquest",
            "ScanShelf", "ScanSide", "ShelfEnd", "ShelfStart", "SideEnd", "SideStart",
        ],
    };
    for (const [module, steps] of Object.entries(gates)) {
        const nodes = resource(module + "/Flow");
        if (module === "ShopEnergy") Object.assign(nodes, resource("ShopEnergy/Search"));
        for (const step of steps) {
            const name = "__" + module + step;
            const node = nodes[name];
            assert.equal(node.recognition, "And", name);
            assert.ok(node.all_of.length > 0, name);
            assert.equal(node.box_index ?? 0, 0, name);
            assert.equal(node.inverse ?? false, false, name);
        }
    }
});

test("秘密商店和体力九个滑动保留路径、时长与上限，仅首滑记录货架", () => {
    const shop = readPipeline("SecretShop");
    const search = resource("ShopEnergy/Search");
    const shopSources = resource("SecretShop/FlowSources");
    const searchSources = resource("ShopEnergy/SearchSources");
    function swipe(node, recognition, begin, end, duration, limit, freezes) {
        assert.equal(node.action, "Swipe");
        assert.equal(node.recognition, "Custom");
        assert.equal(node.custom_recognition, recognition);
        assert.equal(node.repeat ?? 1, 1);
        assert.deepEqual(node.begin, begin);
        assert.deepEqual(node.end, end);
        assert.equal(node.duration, duration);
        assert.equal(node.max_hit, limit);
        assert.deepEqual(node.post_wait_freezes, freezes);
    }
    for (const step of ["Align", "ShowRed", "Slide", "RetrySlide", "LastSlide"]) {
        const name = "__SecretShop" + step;
        const first = step === "Slide";
        const down = step === "Align" || step === "ShowRed";
        const page = first ? "__SecretShopTop" : step === "ShowRed" ? "__SecretShopBottomLayout" : "__SecretShopShelf";
        assert.deepEqual(shopSources[name + "Source"].all_of, [page, "__SecretShopScrollCoins"]);
        if (down) {
            const node = shop[name];
            assert.equal(node.custom_action, "RepeatUntilFoundAction");
            const p = node.custom_action_param;
            assert.equal(p.retry_node, name + "Retry");
            assert.equal(shopSources[p.retry_node].custom_recognition, "SecretShopScroll");
            swipe({...node, action: p.action, ...p.action_param}, "SecretShopScroll", [990, 151], [990, 591], 360);
        }
        else swipe(shop[name], first ? "SecretShopRememberRows" : "SecretShopScroll",
            [990, 591], [990, 371], 150, undefined, {time: 200, target: [1060, 90, 180, 620], rate_limit: 100, timeout: 2000});
    }
    for (const side of [true, false]) {
        assert.equal(search[side ? "__ShopEnergyResetSide" : "__ShopEnergyResetShelf"].custom_action, "ShopEnergyResetSearch");
        const start = side ? [115, 228] : [660, 392];
        const end = side ? [115, 559] : [1010, 392];
        const page = side ? "__ShopEnergyShop" : {recognition: "Or", any_of: ["__ShopEnergyGeneral", "__ShopEnergyExchange"]};
        for (const back of [true, false]) {
            const name = "__ShopEnergy" + (side ? "Side" : "Shelf") + (back ? "Back" : "Forward");
            assert.deepEqual(searchSources[name + "Source"].all_of, [page]);
            swipe(search[name], "ShopEnergyScroll", back ? start : end, back ? end : start,
                side ? 480 : 760, side ? 2 : 3, {rate_limit: 200, time: 200, target: side ? [58, 122, 134, 573] : [323, 150, 926, 472]});
        }
    }
});

test("邮箱批领、确认和关闭报错后仍核原结果，旧列表不能代替回执", () => {
    const flow = readPipeline("Mailbox");
    const {pending, submitted, finish} = modules.Mailbox.stages;
    assert.equal(pending.date, "__MailboxDatePending");
    assert.deepEqual(pending.nodes, ["__MailboxAwaitConfirm", "__MailboxRecheck"]);
    assert.deepEqual(submitted, {date: "__MailboxDateSubmitted", nodes: ["__MailboxResult"]});
    assert.deepEqual(finish, {date: "__MailboxDateFinish", nodes: ["__MailboxAwaitList"]});
    const date = flow[pending.date];
    assert.deepEqual(date.custom_action_param.sub, ["SceneWaitDateHome", "SceneEnterMailbox"]);
    assert.deepEqual(date.next, ["__MailboxRecheck"]);
    assert.deepEqual(flow.__MailboxRecheck.next, [...businessWait(pending.date), "__MailboxSettled", "__MailboxConfirm"]);
    assert.deepEqual(flow[submitted.date].next, ["__MailboxResult"]);
    for (const node of [date, flow[submitted.date]]) assert.equal(node.on_error, undefined);
    assert.deepEqual(flow.__MailboxRecheck.on_error, ["__MailboxRecoverPending"]);
    for (const stage of ["Pending", "Submitted"]) {
        const resume = flow["__MailboxRecover" + stage];
        assert.deepEqual(resume.custom_action_param.sub, ["SceneRecoverUnknown"]);
        assert.deepEqual(resume.next, ["[Anchor]SceneRecoveryRetry", "__Mailbox" + stage + "ReloginResume"]);
    }
    for (const [step, stage, receipts] of [
        ["Claim", pending, ["__MailboxConfirm"]],
        ["Confirm", submitted, ["__MailboxClose", "__MailboxSettled", "__MailboxNoBatch"]],
        ["Close", finish, ["__MailboxReturn"]],
    ]) {
        const action = "__Mailbox" + step;
        const wait = stage.nodes[0];
        assert.equal(flow[action].custom_action, "RepeatUntilFoundAction");
        assert.equal(flow[action].custom_action_param.retry_node, action);
        assert.deepEqual(flow[action].custom_action_param.input_after, []);
        assert.equal(flow[action].repeat ?? 1, 1);
        const timeout = {Claim: "__MailboxRecoverPending", Confirm: "__MailboxRecoverSubmitted", Close: "__MailboxRecoverList"};
        checkResultRoute(flow, action, "__MailboxRecheck" + step, wait, [timeout[step]]);
        assert.deepEqual(flow[wait].next, [...businessWait(stage.date), ...receipts]);
    }
    assert.deepEqual(flow.__MailboxSettled.all_of, ["__MailboxEmptyText", "__MailboxReturn"]);
    assert.ok(flow.__MailboxConfirm.custom_action_param.wait_nodes.includes("__MailboxNoBatchText"));
    assert.deepEqual(flow.__MailboxNoBatch.all_of, ["__MailboxNoBatchText", "__MailboxReturn"]);
    assert.deepEqual(flow.__MailboxNoBatch.custom_action_param.sub, ["SceneAnyEnterHome"]);
    assert.deepEqual(flow.__MailboxReturn.all_of, [
        "InMailbox",
        business("MailboxSettled"),
    ]);
    assert.deepEqual(flow.__MailboxSettled.custom_action_param.sub, ["SceneAnyEnterHome"]);
});

test("每日召唤只提交免费单抽，点击报错仍只等结果，动画超时或未决日切即停止", () => {
    const flow = readPipeline("DailyFreeSummon");
    const rule = modules.DailyFreeSummon;
    const submitted = rule.stages.submitted;
    assert.equal(submitted.date, "__SummonUnconfirmedDate");
    assert.deepEqual(submitted.nodes, ["__SummonWait"]);
    assert.deepEqual(rule.stages.choose, {date: submitted.date, relogin: "__SummonDateRelogin", nodes: ["__SummonChoose"]});
    const choices = ["__SummonWishPrompt", "__SummonPaid", "__SummonSetup", "__SummonDraw"];
    assert.deepEqual(flow.__SummonEnter.next, [...businessWait(rule.date), ...choices, "__SummonChoose", "__SummonScroll"]);
    assert.deepEqual(flow.__SummonScroll.next, flow.__SummonEnter.next);
    assert.equal(flow.__SummonScroll.custom_action_param.action, "Swipe");
    assert.deepEqual(flow[rule.date].next, ["__SummonStart"]);
    assert.deepEqual(flow.__SummonChoose.next, [...businessWait(submitted.date).with(2, rule.stages.choose.relogin), ...choices]);
    assert.equal(flow.__SummonChoose.on_error, undefined);
    const draw = flow.__SummonDraw;
    assert.equal(draw.custom_action, "RepeatUntilNotFoundAction");
    assert.equal(draw.custom_action_param.wait_node, "__SummonDraw");
    assert.equal(draw.custom_action_param.retry_node, "__SummonDraw");
    assert.equal(draw.repeat ?? 1, 1);
    assert.deepEqual(resource("DailyFreeSummon/FlowSources").__SummonDrawSource.all_of, [
        "__SummonSingle", "__SummonCovenant", business("SummonFreeSingle"),
    ]);
    assert.deepEqual(draw.next, ["__SummonWait"]);
    assert.deepEqual(draw.on_error, ["__SummonRecheckDraw"]);
    assert.deepEqual(flow.__SummonRecheckDraw.next, draw.next);
    const wait = flow.__SummonWait;
    assert.equal(wait.timeout, 20000);
    assert.deepEqual(wait.next, [
        ...businessWait("__SummonUnconfirmedDate"), "__SummonLogArtifact", "__SummonLogHero", "__SummonWishPrompt",
    ]);
    for (const node of [wait, flow.__SummonRecheckDraw]) {
        assert.equal(node.action ?? "DoNothing", "DoNothing");
        assert.deepEqual(node.on_error, node === wait ? ["SceneWaitForReceipt"] : undefined);
    }
    checkUnconfirmedDate(flow[submitted.date]);
    assert.deepEqual(flow.__SummonWishPrompt.next, ["FailedNode"]);
    for (const key of ["__SummonTap", "__SummonInterval", "__SummonRecheck", "__SummonRecheckTap"]) {
        assert.equal(flow[key], undefined);
    }
});

test("体力付款前先核余额且不重置滑动次数，付款后只等对应奖励或售罄，日切回厅重扫", () => {
    const flow = resource("ShopEnergy/Flow");
    const search = resource("ShopEnergy/Search");
    const prefix = businessWait(modules.ShopEnergy.date);
    const date = flow[modules.ShopEnergy.date];
    assert.deepEqual(date.custom_action_param.sub, ["SceneWaitDateHome"]);
    assert.deepEqual(date.next, ["__ShopEnergyStart"]);
    assert.equal(date.on_error, undefined);
    for (const kind of ["Friendship", "Conquest"]) {
        const base = "__ShopEnergy" + kind;
        const find = search["__ShopEnergyFind" + kind];
        assert.equal(search["__ShopEnergyCheck" + kind], undefined);
        assert.equal(find.anchor.ShopEnergyTarget, base + "Card");
        assert.equal(find.anchor.ShopEnergySold, base + "Sold");
        assert.deepEqual(find.next, [...prefix, "__ShopEnergyResetShelf"]);
        assert.equal(flow[base + "Card"].next[prefix.length], base + "Short");
        const friendship = kind === "Friendship";
        const page = friendship ? "__ShopEnergyGeneral" : "__ShopEnergyExchange";
        const results = [base + "Reward", base + "Sold"];
        assert.deepEqual(flow[results[0]].all_of, ["__ShopEnergyActionReward", page]);
        assert.deepEqual(flow[results[1]].all_of, [results[1] + "Source"]);
        const sold = resource("ShopEnergy/FlowSources")[results[1] + "Source"].all_of;
        assert.deepEqual(sold.slice(-1), [page]);
        assert.deepEqual(sold[0].expected, flow[base + "Card"].all_of[0].expected);
        assert.equal(sold[2].roi, "card");
        assert.deepEqual(sold[2].expected, ["^[0-9]+(?:小时|分钟|秒)后可购买$"]);
        for (const result of results) {
            assert.equal(flow[result].on_error, undefined);
            if (friendship) assert.deepEqual(flow[result].next, [...prefix, "__ShopEnergyToExchange", "__ShopEnergyFindExchange"]);
            else {
                assert.deepEqual(flow[result].custom_action_param.sub, ["SceneAnyEnterHome"]);
                assert.equal(flow[result].next, undefined);
            }
        }
        for (const suffix of friendship ? ["Friendship"] : ["Single", "One", "Two", "Max"]) {
            const name = "__ShopEnergyBuy" + suffix;
            verifiedSubmit(flow[name], name, {input_after: friendship ? results : [], input_resume: "__ShopEnergyDate"});
            assert.equal(flow[name].max_hit, undefined);
            assert.equal(flow[name].anchor?.ShopEnergySubmitted, undefined);
            assert.deepEqual(flow[name].next, [...prefix, ...results]);
        }
    }
    for (const direction of ["Back", "Forward"]) {
        assert.equal(search["__ShopEnergySide" + direction].max_hit, 2);
        assert.equal(search["__ShopEnergyShelf" + direction].max_hit, 3);
    }
});

test("精灵之森启动先处理遗留回执，再尝试导航，关闭次数与业务扫描共用", () => {
    const flow = JSON.parse(readFlow("Forest"));
    const start = flow[modules.Forest.wake.target];
    const receipts = ["__ForestClosePenguin", "__ForestCloseFlower", "__ForestCloseMola"];
    assert.equal(start.action ?? "DoNothing", "DoNothing");
    assert.deepEqual(start.next, [
        "SceneLoginRequired",
        network,
        modules.Forest.date + "Relogin",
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
        const source = resource("Forest/FlowSources")[name + "Source"];
        assert.equal(source.box_index, 1);
        assert.deepEqual(source.all_of.slice(1), ["InDialogCloseReady"]);
        checkRepeat(flow[name], name, name, name, 0, []);
        assert.deepEqual(flow[name].next, navigate.next);
    }
});

test("精灵之森只在页面就绪且无可用按钮和奖励回执时回厅", () => {
    const flow = JSON.parse(readFlow("Forest"));
    const recognition = JSON.parse(
        readFileSync(new URL("../../assets/resource/pipeline/Forest/Recognition.json", import.meta.url), "utf8"),
    );
    const pending = recognition.__ForestPending.any_of;
    const titles = ["__ForestPenguinReceiptTitle", "__ForestFlowerReceiptTitle", "__ForestMolaReceiptTitle"];
    assert.equal(recognition.__ForestReceiptVisible.recognition, "Or");
    assert.deepEqual(recognition.__ForestReceiptVisible.any_of, titles);
    assert.equal(recognition.__ForestMolaRestText.recognition, "OCR");
    assert.deepEqual(recognition.__ForestMolaRestText.roi, [960, 469, 150, 23]);
    assert.deepEqual(recognition.__ForestMolaRestText.expected, ["休息期"]);
    const stage = modules.Forest.stages.pending;
    const receipts = {
        Penguin: ["__ForestClosePenguin"],
        Flower: ["__ForestCloseFlower"],
        Mola: ["__ForestCloseMola", "__ForestMolaResting"],
        Care: ["__ForestCareDisabled", "[Anchor]ForestCareResult"],
    };
    assert.deepEqual(stage.nodes, [
        "__ForestAwaitPenguin", "__ForestAwaitFlower", "__ForestAwaitMola", "__ForestCareDispatch", "__ForestAwaitCare",
    ]);
    assert.equal(stage.date, "__ForestUnconfirmedDate");
    checkUnconfirmedDate(flow[stage.date]);
    for (const [kind, results] of Object.entries(receipts)) {
        const action = kind === "Care" ? "__ForestCare" : "__ForestClaim" + kind;
        const ready = "__Forest" + kind + "Ready";
        const wait = "__ForestAwait" + kind;
        const source = resource("Forest/FlowSources")[action + "Source"];
        assert.equal(source.recognition, "And");
        assert.deepEqual(source.all_of, kind === "Mola" ? [ready, business("ForestMolaAvailable")] : [ready]);
        assert.equal(flow[action].max_hit, 1);
        if (kind !== "Care") {
            checkRepeat(flow[action], action, action, action, 0, []);
            checkResultRoute(flow, action, "__ForestRecheck" + kind, wait);
        }
        assert.deepEqual(recognition[ready].all_of.slice(-1), ["InForest"]);
        assert.deepEqual(flow[wait].next, [...businessWait(stage.date), ...results]);
        assert.ok(pending.includes(ready));
    }
    const gate = flow.__ForestCare;
    const resume = flow.__ForestCareResume;
    const dispatch = flow.__ForestCareDispatch;
    const rewards = [
        "__ForestClosePenguin", "__ForestCloseFlower", "__ForestCloseMola",
        "__ForestClaimPenguin", "__ForestClaimFlower", "__ForestClaimMola",
    ];
    assert.deepEqual(flow.__ForestScan.next, [
        ...businessWait(modules.Forest.date), ...rewards, "[Anchor]ForestCareEntry", "__ForestFinish",
    ]);
    // 只有未发出的照料能从领奖返回；实际发送后只允许核本笔结果。
    const anchors = Object.fromEntries(Object.entries(flow)
        .filter(([, node]) => node.anchor?.ForestCareEntry !== undefined)
        .map(([name, node]) => [name, node.anchor.ForestCareEntry]));
    assert.deepEqual(anchors, {
        __ForestStart: "__ForestCare",
        __ForestCare: "__ForestCareResume",
        __ForestCareFrom0: "__ForestCare",
        __ForestCareFrom1: "__ForestCare",
        __ForestCareFrom2: "__ForestCare",
    });
    for (const node of Object.values(flow)) {
        if (node.custom_action === "ClearHitCount") {
            assert.ok(!node.custom_action_param.nodes.includes("__ForestCare"));
        }
    }
    assert.equal(resume.max_hit, undefined);
    assert.equal(resume.recognition, "And");
    assert.deepEqual(gate.all_of, ["__ForestCareSource"]);
    assert.deepEqual(resource("Forest/FlowSources").__ForestCareSource.all_of, [
        "__ForestCareReady",
    ]);
    assert.deepEqual(resume.all_of, gate.all_of);
    for (const node of [gate, resume, dispatch]) {
        assert.equal(node.action, undefined);
        assert.equal(node.on_error, undefined);
    }
    assert.deepEqual(gate.next, ["__ForestCareDispatch"]);
    assert.deepEqual(resume.next, gate.next);
    assert.deepEqual(dispatch.next, [
        ...businessWait(stage.date), ...rewards,
        "__ForestCareFrom0", "__ForestCareFrom1", "__ForestCareFrom2", "__ForestFinish",
    ]);
    const countText = n => ({
        recognition: "OCR", roi: [1112, 534, 133, 45], expected: ["^照料[（(]\\s*" + n + "\\s*/\\s*3[)）]$"],
    });
    const green = recognition.__ForestCareGreen;
    assert.deepEqual(recognition.__ForestCareReady.all_of, [
        {recognition: "OCR", roi: [1112, 534, 133, 45], expected: ["照料[（(]\\s*[012]\\s*/\\s*3[)）]"]},
        "__ForestCareGreen", "InForest",
    ]);
    assert.deepEqual(
        [green.recognition, green.roi, green.method, green.lower, green.upper, green.count],
        ["ColorMatch", [1080, 554, 80, 18], 40, [35, 100, 60], [85, 255, 255], 480],
    );
    assert.equal(recognition.__ForestCareGray.recognition, "And");
    assert.deepEqual(recognition.__ForestCareGray.all_of, [
        "InForest", business("ForestCareCooling"),
        {recognition: "ColorMatch", roi: [1082, 542, 31, 25], method: 40, lower: [80, 0, 100], upper: [125, 95, 190], count: 120},
    ]);
    for (const n of [0, 1, 2]) {
        const from = "__ForestCareFrom" + n;
        const to = "__ForestCareTo" + (n + 1);
        const source = resource("Forest/FlowSources")[from + "Source"];
        assert.equal(source.recognition, "And");
        assert.deepEqual(source.all_of, [
            countText(n), "__ForestCareGreen", "InForest",
        ]);
        checkRepeat(flow[from], from, from, from, 0, []);
        assert.deepEqual(flow[from].anchor, {ForestCareResult: to, ForestCareEntry: "__ForestCare"});
        checkResultRoute(flow, from, "__ForestRecheckCare", "__ForestAwaitCare");
        assert.equal(flow[to].recognition, "And");
        assert.deepEqual(flow[to].all_of, [countText(n + 1), "__ForestCareGray"]);
        assert.equal(flow[to].action, undefined);
        assert.equal(flow[to].on_error, undefined);
        assert.deepEqual(flow[to].next, ["__ForestScan"]);
    }
    for (const [name, ready, proof] of [
        ["__ForestCareDisabled", "__ForestCareReady", [
            {recognition: "ColorMatch", roi: [1073, 558, 17, 11], method: 6, lower: [105], upper: [135], count: 30},
            {recognition: "ColorMatch", roi: [1108, 544, 100, 29], method: 4, lower: [20, 35, 65], upper: [75, 100, 135], count: 2700},
        ]],
        ["__ForestMolaResting", "__ForestMolaReady", ["__ForestMolaRestText"]],
    ]) {
        assert.equal(flow[name].recognition, "And");
        assert.deepEqual(flow[name].all_of, [
            "InForest", ...proof,
        ]);
        assert.equal(flow[name].action, undefined);
        assert.deepEqual(flow[name].next, ["__ForestScan"]);
    }
    for (const kind of ["Penguin", "Flower", "Mola"]) {
        const title = resource("Forest/FlowSources")[`__ForestClose${kind}Source`].all_of[0];
        assert.equal(title, `__Forest${kind}ReceiptTitle`);
        assert.equal(recognition[title].recognition, "OCR");
        assert.ok(pending.includes(title));
    }
    assert.deepEqual(flow.__ForestFinish.all_of, [
        "InForest",
        business("ForestFinished"),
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
    for (const [name, stage] of [["__SecretShopBookBuy", "purchase"], ["__SecretShopBookPay", "purchase"], ["__SecretShopConfirmRefresh", "submitted"]]) {
        const altered = structuredClone(original);
        const next = altered[name].next;
        assert.ok(shop.stages[stage]?.date, stage);
        const index = next.indexOf(shop.stages[stage].date);
        assert.ok(index >= 0, name);
        next[index] = shop.date;
        assert.throws(() => expand(JSON.stringify(altered), shop), new RegExp(name + ".*冲突"));
    }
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

test("骑士团与首领分流回执、网络和日切，重登后仍核原开战和开箱结果", () => {
    const overlay = resource("Interface/InScene/Overlay").InNetworkDisconnected;
    assert.equal(overlay.recognition, "Or");
    assert.deepEqual(overlay.any_of, ["__ScenePrivateReturnTitle", "__ScenePrivateDisconnectCloseSource"]);
    assert.equal(overlay.action, undefined);
    const guild = {...resource("Interface/SceneGuild"), ...resource("SceneManager/SceneGuild")};
    const blocked = guild.__ScenePrivateGuildBlocked;
    assert.equal(blocked.custom_action, "FalseAction");
    checkRoundSource(blocked, "__ScenePrivateGuildReceiptPending");
    assert.deepEqual(guild.__ScenePrivateGuildBlockedSource.any_of, [
        "InNetworkDisconnected", "InDateChange", "InCommonPopup", "__ScenePrivateGuildReceiptPending",
    ]);
    assert.deepEqual(guild.__ScenePrivateGuildReceiptPending.any_of, [
        "__ScenePrivateGuildSupportTitle", "__ScenePrivateGuildSignInTitle",
    ]);
    for (const name of [
        "SceneEnterGuild", "SceneEnterWorldBoss", "__ScenePrivateGuildMenu",
        "__ScenePrivateToGuild", "__ScenePrivateOpenWorldBoss",
    ]) {
        assert.deepEqual(guild[name].next.slice(0, 5), [
            "SceneLoginRequired", "[JumpBack]SceneCloseGuildSupportReceipt", "[JumpBack]SceneCloseGuildSignInReceipt",
            "__ScenePrivateGuildBlocked", "[JumpBack]SceneWaitNetworkExit",
        ], name);
    }
    assert.deepEqual(guild.__ScenePrivateOpenGuild.next, [
        "SceneLoginRequired", "[JumpBack]SceneCloseGuildSupportReceipt", "[JumpBack]SceneCloseGuildSignInReceipt",
        "__ScenePrivateGuildBlocked", "[JumpBack]SceneWaitNetworkExit",
        "__ScenePrivateDateToGuildRelogin", "__ScenePrivateDateToGuild", "[JumpBack]SceneHandleCommonPopup",
        "SceneOperationHome", "[JumpBack]__ScenePrivateGuildEntryClose", "__ScenePrivateGuildReached",
    ]);
    assert.deepEqual(guild.__ScenePrivateGuildEntryCloseSource.all_of, ["InDialogCloseReady"]);
    const flow = readPipeline("WorldBoss");
    assert.equal(flow.__WorldBossLoading, undefined);
    assert.equal(modules.WorldBoss.network, undefined);
    assert.equal(flow.__WorldBossInterrupted.action, undefined);
    assert.equal(flow.WorldBoss.on_error, undefined);
    assert.deepEqual(flow.__WorldBossAwaitCount.on_error, ["__WorldBossUnknown"]);
    assert.deepEqual(flow.__WorldBossUnknown.custom_action_param.sub, ["SceneRecoverUnknown"]);
    assert.deepEqual(flow.__WorldBossRoundDate.anchor, {WorldBossReselect: "WorldBoss"});
    assert.deepEqual(flow.__WorldBossDate.next, ["WorldBoss"]);
    for (const scene of [guild.__ScenePrivateDateToGuild, guild.__ScenePrivateDateToWorldBoss]) {
        assert.equal(scene.anchor.WorldBossNavigationDate, "WorldBoss");
    }
    assert.equal(flow.__WorldBossAwaitCount.anchor.WorldBossNavigationDate, "");
    for (const stage of ["First", "Last", "FirstReloginResume", "LastReloginResume", "OneReloginResume", "EmptyReloginResume"]) {
        const next = flow["__WorldBoss" + stage].next;
        assert.equal(next[next.indexOf("[JumpBack]SceneHandleCommonPopup") + 1], "[Anchor]WorldBossNavigationDate");
    }
    assert.deepEqual(flow.__WorldBossInterrupted.any_of, ["InNetworkDisconnected", "InCommonPopup"]);
    for (const [step, wait] of [["Launch", "__WorldBossWaitBattle"], ["Open", "__WorldBossWaitLoot"]]) {
        const action = flow["__WorldBoss" + step];
        const recheck = "__WorldBossRecheck" + step;
        assert.deepEqual(action.next, [wait]);
        assert.deepEqual(action.on_error, [recheck]);
        assert.deepEqual(flow[recheck].next, [wait]);
        assert.equal(flow[recheck].action, undefined);
        assert.equal(flow[recheck].on_error, undefined);
    }
    assert.deepEqual(flow.__WorldBossWaitLoot.next, [
        "SceneLoginRequired", "[JumpBack]SceneWaitNetworkExit", "__WorldBossRoundRelogin",
        "__WorldBossRoundDate", "[JumpBack]SceneHandleCommonPopup", "__WorldBossLoot",
    ]);
});

test("世界首领战按轮次补点，跳过耗尽后仍等待奖励，不重进开战或跳过", () => {
    const flow = readPipeline("WorldBoss");
    const glyphs = {
        ChooseTwo: ["Choose", 1137, 646, 104, 41], ChooseOne: ["Choose", 1137, 646, 104, 41],
        Compose: ["Compose", 1016, 636, 143, 46], Configure: ["Configure", 111, 636, 105, 39],
        Launch: ["Launch", 868, 634, 101, 43], Skip: ["Skip", 1045, 14, 60, 40],
        Open: ["Open", 585, 604, 110, 44], Loot: ["Confirm", 585, 604, 110, 44],
        Settle: ["Confirm", 1121, 639, 65, 42],
    };
    for (const [risk, steps] of Object.entries({
        normal: ["Exit"],
        selection: ["ChooseTwo", "ChooseOne", "Compose", "Configure"],
        irreversible: ["Launch", "Skip", "Open", "Loot", "Settle"],
    })) {
        for (const step of steps) {
            const name = "__WorldBoss" + step;
            const node = flow[name];
            const source = name + "Source";
            checkRoundSource(node, source);
            assert.equal(node.pre_wait_freezes, undefined, name);
            assert.equal(flow[source].recognition, "And", name);
            if (step === "Exit") {
                assert.equal(flow[source].box_index ?? 0, 0, name);
            } else {
                const [label, ...roi] = glyphs[step];
                assert.equal(flow[source].box_index, flow[source].all_of.length - 1, name);
                assert.deepEqual(flow[source].all_of.at(-1), {
                    recognition: "TemplateMatch", roi, template: "WorldBoss/" + label + ".png", threshold: 0.9,
                }, name);
            }
            if (step !== "Skip") {
                const wait = step === "Configure" ? ["__WorldBossFull", "InNetworkDiamond", "InNetworkPrompt", "InDateChange", "InLogin", "InCommonPopup"] : name;
                const after = ["Exit", "ChooseOne", "ChooseTwo"].includes(step) ? [] : ["__WorldBossFirstReceipt"];
                checkRepeat(node, name, wait, name, 0, after);
            }
            assert.equal(node.repeat ?? 1, 1, name);
        }
    }
    for (const [step, condition] of Object.entries({
        ChooseTwo: "TwoLeft", ChooseOne: "OneLeft", Exit: "Empty", Configure: "Formation", Launch: "Ready",
    })) {
        const checks = flow["__WorldBoss" + step + "Source"].all_of;
        assert.deepEqual(step === "Exit" ? checks : checks.slice(0, -1), ["__WorldBoss" + condition]);
    }
    assert.deepEqual(flow.__WorldBossComposeSource.all_of.slice(1, -1), ["__WorldBossSelected", "__WorldBossAssist"]);
    for (const [step, text] of [["Open", "^全部开启$"], ["Loot", "^确认$"]]) {
        const checks = flow["__WorldBoss" + step + "Source"].all_of;
        assert.deepEqual(checks[0].expected, [text]);
        assert.deepEqual(checks.slice(1, -1), ["__WorldBossRewardTitle"]);
    }
    assert.deepEqual(flow.__WorldBossSettleSource.all_of[1].expected, ["^战斗结果$"]);
    const filled = flow.__WorldBossFilled;
    assert.deepEqual(filled.all_of, ["__WorldBossFull", "__WorldBossFormation"]);
    assert.deepEqual(filled.pre_wait_freezes, {time: 200, target: [24, 454, 806, 54], threshold: 0.99, rate_limit: 100});
    assert.equal(filled.next.at(-1), "__WorldBossLaunch");
    const done = flow.__WorldBossDone;
    assert.equal(done.recognition, "And");
    assert.deepEqual(done.all_of, ["InGuild"]);
    assert.equal(done.box_index ?? 0, 0);
    assert.equal(done.action, undefined);
    const skip = flow.__WorldBossSkip;
    assert.equal(skip.custom_action, "RepeatUntilNotFoundAction");
    assert.deepEqual(skip.custom_action_param, {
        action: "Click",
        wait_node: "__WorldBossSkip",
        retry_node: "__WorldBossSkip", input_after: ["__WorldBossFirstReceipt"],
        ...riskParam("__WorldBossSkip"),
        repeat_count: 3,
        interval_ms: 3000,
    });
    assert.equal(flow.__WorldBossSkipSource.box_index, 2);
    assert.deepEqual(skip.next, ["__WorldBossWaitRewards"]);
    assert.deepEqual(skip.on_error, ["__WorldBossSkipExhausted"]);
    assert.deepEqual(flow.__WorldBossSkipExhausted.next, skip.next);
    const wait = flow.__WorldBossWaitRewards;
    assert.equal(flow.__WorldBossWaitBattle.timeout, 300000);
    assert.equal(wait.timeout, 300000);
    assert.ok(!wait.action && !flow.__WorldBossSkipExhausted.action);
    for (const name of ["__WorldBossWaitBattle", "__WorldBossWaitRewards", "__WorldBossWaitLoot"]) {
        assert.deepEqual(flow[name].on_error, ["SceneResumeBusiness"]);
        assert.equal(flow[name].anchor.SceneRecoveryWait, name);
        assert.equal(flow[name].anchor.SceneRecoveryReenter, "__WorldBossRoundReloginResume");
    }
    assert.deepEqual(wait.next, [
        "SceneLoginRequired",
        "[JumpBack]SceneWaitNetworkExit",
        "__WorldBossRoundRelogin",
        "__WorldBossRoundDate",
        "[JumpBack]SceneHandleCommonPopup",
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
        assert.equal(flow[name].custom_action, "RepeatUntilNotFoundAction");
        assert.equal(flow[name].repeat ?? 1, 1);
    }
});

test("竞技场复拍绑定原档位，后排仅本轮有效时取原目标框", () => {
    const flow = readPipeline("Arena");
    for (const name of Object.values(repeatRisks["Arena/Flow"]).flat()) {
        if (name === "__ArenaRefresh") continue;
        const node = flow[name];
        const source = name + "Source";
        if (name === "__ArenaRefreshFree" || name === "__ArenaRefreshGold") {
            assert.equal(node.recognition, "And");
            assert.deepEqual(node.all_of, [source, business("ArenaRefreshInTime")]);
            assert.equal(node.box_index ?? 0, 0);
        } else if (name === "__ArenaEnableAuto") {
            assert.equal(node.recognition, "Custom");
            assert.equal(node.custom_recognition, "ArenaAutoSwitch");
            assert.deepEqual(flow[source].all_of, ["__ArenaAutoOff", "__ArenaField"]);
            assert.equal(node.custom_action_param.wait_node, "__ArenaAutoOff");
            assert.equal(node.custom_action_param.retry_node, name);
            assert.deepEqual(flow.__ArenaAutoOn.all_of, [
                "__ArenaField", {recognition: "Custom", custom_recognition: "BattleAutoConfirmed"},
            ]);
        } else {
            checkRoundSource(node, source);
        }
        assert.equal(flow[source].recognition, "And", name);
        assert.equal(flow[source].box_index ?? 0, name === "__ArenaSelectSky" ? 1 : 0, name);
        assert.deepEqual(node.pre_wait_freezes, flow[source].pre_wait_freezes, name);
    }
    for (const name of ["__ArenaWonSource", "__ArenaLostSource"]) {
        assert.deepEqual(flow[name].pre_wait_freezes, {time: 500, target: [463, 170, 364, 469], rate_limit: 500});
    }
    for (const [key, target] of Object.entries({
        PvpList: "__ArenaPvpListSource", PvpPrepare: "InArenaTeamReady",
        NpcPrepare: "__ArenaNpcPrepareSource", SkyReady: "__ArenaSkyReadySource",
    })) {
        const node = flow["__Arena" + key];
        assert.equal(node.recognition, "And");
        assert.deepEqual(node.all_of, [target]);
        assert.equal(node.box_index ?? 0, 0);
    }
    assert.equal(flow.__ArenaNpcList.custom_recognition, "ArenaStableNpcList");
    assert.equal(flow.__ArenaNpcList.pre_wait_freezes, undefined);
    assert.deepEqual(flow.__ArenaNpcListSource.all_of, ["InArenaNpc"]);
    assert.deepEqual(flow.__ArenaNpcListSource.pre_wait_freezes,
        {time: 600, target: [295, 169, 695, 369], threshold: 0.99, rate_limit: 600});
    assert.deepEqual(flow.__ArenaPvpListSource, {recognition: "And", all_of: ["InArenaPvp"]});
    assert.deepEqual(flow.__ArenaNpcPrepareSource.all_of, [
        "__ArenaNpcReward", {recognition: "Or", any_of: ["__ArenaFight", "__ArenaQuick"]},
    ]);
});

test("竞技场购旗多选默认只用友情点，天空石须显式选中且受次数限制", () => {
    const {task, option} = JSON.parse(readFileSync(new URL("../../assets/tasks/Arena.json", import.meta.url), "utf8"));
    for (const entry of task) assert.ok(entry.option.includes("ArenaFlags"));
    assert.equal(option.ArenaFlags.type, "checkbox");
    assert.deepEqual(option.ArenaFlags.default_case, ["Friendship"]);
    const [friend, sky] = option.ArenaFlags.cases;
    const flow = resource("Arena/Flow");
    assert.equal(flow.__ArenaBuyFriendship.enabled, false);
    assert.equal(friend.pipeline_override.__ArenaBuyFriendship.enabled, true);
    assert.deepEqual(sky.option, ["ArenaSkyLimit"]);
    for (const key of ["__ArenaSelectSky", "__ArenaSkyReady"]) {
        assert.equal(flow[key].enabled, false);
        assert.equal(sky.pipeline_override[key].enabled, true);
    }
    assert.equal(flow.__ArenaBuySky.max_hit, 0);
    assert.equal(option.ArenaSkyLimit.inputs[0].default, "0");
});

test("竞技场双入口同窗按需补点，日切及中断按原模式恢复，保留用户配置额度", () => {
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
        rule.date + "Relogin",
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
        const node = "__Arena" + name;
        const submit = flow[node];
        const after = name.startsWith("Refresh") ? ["__ArenaChanged"] : name === "BuyFriendship" ? [] :
            ["__ArenaWon", "__ArenaQuickWon", "__ArenaLost"];
        const policy = {input_after: after};
        // 缺旗后重新开战或确认时只恢复观察窗口，结算前沿用原次数。
        if (["NpcStart", "PvpStart", "MissingHeroConfirm", "EquipConfirm"].includes(name)) {
            policy.input_resume = "__ArenaFlagOffer";
        }
        if (name.startsWith("Refresh")) {
            checkRepeat(submit, node, ["InCommonPopup", "InDateChange", "InLogin", "EmptyNode"], node, 0, after);
            assert.equal(submit.anchor.ArenaRefreshPhase, node);
        } else verifiedSubmit(submit, node, policy);
        assert.equal(submit.anchor?.ArenaPending, undefined);
        if (name.startsWith("Buy")) assert.equal(submit.anchor?.ArenaFlagsPending, undefined);
        const checks = flow[node + "Source"].all_of;
        if (name.startsWith("Buy")) assert.ok(checks.includes("__ArenaFlagDialog"));
        if (name.startsWith("Refresh")) assert.deepEqual(checks, [business("Arena" + name)]);
        assert.deepEqual(submit.next.slice(0, prefix.length), prefix);
        if (name.startsWith("Refresh")) {
            assert.deepEqual(submit.next.slice(prefix.length), ["__ArenaRefreshWatch"]);
        } else {
            // 购旗后先回列表、备战或进入战斗。原框短暂被遮挡时不能直接再次消耗外层次数。
            assert.equal(submit.next.includes("__ArenaFlagOffer"), !name.startsWith("Buy"));
            for (const warning of ["ArenaMissingHeroConfirm", "ArenaEquipConfirm"]) {
                assert.ok(!submit.next.includes("__" + warning));
                assert.equal(submit.next.includes("[Anchor]" + warning), node !== "__" + warning);
                if (node === "__" + warning) assert.equal(submit.anchor[warning], "");
            }
        }
    }
    for (const key of ["__ArenaNpcStart", "__ArenaPvpStart", "__ArenaFlagOffer"]) {
        assert.equal(flow[key].anchor.ArenaMissingHeroConfirm, "__ArenaMissingHeroConfirm");
        assert.equal(flow[key].anchor.ArenaEquipConfirm, "__ArenaEquipConfirm");
    }
    const recovery = ["__ArenaRecover", "FailedNode"];
    for (const key of [
        "NpcPick", "NpcChallenge", "First", "Second", "Third", "CheckFirst", "CheckSecond", "CheckThird",
        "DisableQuick", "SelectSky", "Refresh",
    ]) {
        const node = flow["__Arena" + key];
        assert.equal(node.anchor?.ArenaPending, undefined, key);
        assert.deepEqual(node.next.slice(0, prefix.length), prefix, key);
    }
    for (const key of ["__ArenaCancelFlags", "__ArenaCancelRefresh"]) {
        assert.equal(flow[key].anchor?.ArenaPending, undefined);
        assert.equal(flow[key].anchor.ArenaExit, "__ArenaFinish");
    }
    for (const [key, targets] of Object.entries({
        Recovery: ["__ArenaQuickWon", "__ArenaWon", "__ArenaLost", "[Anchor]ArenaPick"],
        Win: ["[JumpBack]__ArenaPromotionReward", "[JumpBack]__ArenaPromotionConfirm", "[Anchor]ArenaAfterWin"],
        Loss: ["[Anchor]ArenaDefeat"],
    })) {
        const wait = flow["__ArenaCheck" + key];
        assert.deepEqual(wait.next, [...prefix, ...targets, "__ArenaHomeResume"]);
        assert.equal(wait.action, undefined);
        assert.deepEqual(wait.on_error, recovery);
    }
    assert.deepEqual(flow[rule.interrupt].custom_action_param.sub, ["SceneWaitDateHome"]);
    assert.deepEqual(flow[rule.interrupt].next, ["[Anchor]ArenaResume"]);
    assert.deepEqual(flow.__ArenaHomeResume.next, ["[Anchor]ArenaResume"]);
    assert.ok(resource("Interface/SceneRecovery").SceneRecoveryKnown.any_of.includes("__ArenaField"));
    assert.deepEqual(flow[rule.date].next, ["[Anchor]ArenaResume"]);
    assert.deepEqual(flow.__ArenaRecover.next, ["[Anchor]SceneRecoveryRetry", "[Anchor]ArenaResume"]);
    for (const key of ["__ArenaQuickWon", "__ArenaWon", "__ArenaLost"]) {
        assert.equal(flow[key].anchor?.ArenaPending, undefined);
        assert.equal(flow[key].anchor?.ArenaFlagsPending, undefined);
    }
    assert.equal(flow.__ArenaChanged.anchor?.ArenaPending, undefined);
    assert.equal(flow.__ArenaChanged.all_of[2].custom_recognition, "ArenaNewOpponents");
    const recognition = resource("Arena/Recognition");
    const ranks = ["First", "Second", "Third"];
    const selected = ranks.map((_, i) => "__ArenaSelected" + (i + 1));
    const visible = "__ArenaSelectionVisible";
    const checks = ranks.map(rank => "__ArenaCheck" + rank);
    const clear = ["InArenaPvp"];
    function source(name, conditions, type = "And") {
        const node = recognition[name];
        assert.equal(node.recognition, type, name);
        assert.equal(node.box_index ?? 0, 0, name);
        assert.deepEqual(node[type === "And" ? "all_of" : "any_of"], conditions, name);
        for (const key of ["action", "next", "on_error", "anchor"]) assert.equal(node[key], undefined, name);
    }
    assert.deepEqual(flow.__ArenaChanged.all_of.slice(0, 2), ["__ArenaUnselectedList", "__ArenaListAnchor"]);
    assert.deepEqual(recognition.__ArenaCanRefresh.all_of.slice(1), ["__ArenaRed1", "__ArenaRed2", "__ArenaRed3"]);
    source("__ArenaListClear", clear);
    assert.ok(flow.__ArenaPvpList.next.indexOf("__ArenaInterrupted") < flow.__ArenaPvpList.next.indexOf("__ArenaRefresh"));
    source(visible, [...selected, "__ArenaChallenge"], "Or");
    source("__ArenaUnselectedList", ["__ArenaListClear", business("ArenaIdleList")]);
    assert.equal(flow.ArenaPvp.anchor.ArenaAfterWin, "__ArenaPvpList");
    assert.equal(flow.__ArenaChanged.custom_action, "ArenaRefreshReceipt");
    assert.deepEqual(flow.__ArenaPvpList.next, [
        ...prefix, ...ranks.map(rank => "__ArenaChosen" + rank), ...ranks.map(rank => "__ArenaTarget" + rank),
        "__ArenaRefresh",
    ]);
    assert.deepEqual(flow.__ArenaChoiceVisible, {
        recognition: "Or", any_of: [visible, ...ranks.map(rank => "__ArenaCan" + rank)],
    });
    assert.deepEqual(flow.__ArenaRefreshSource.all_of, ["__ArenaCanRefresh", "__ArenaListClear"]);
    for (const [index, rank] of ranks.entries()) {
        const ready = "__ArenaChallengeReady" + (index + 1);
        assert.equal(flow[ready].recognition, "And");
        assert.equal(flow[ready].box_index ?? 0, 0);
        assert.deepEqual(flow[ready].all_of, ["__ArenaChallenge", selected[index], "__ArenaAvailable" + (index + 1), ...clear]);
        assert.equal(flow[ready].action ?? "DoNothing", "DoNothing");
        const can = "__ArenaCan" + rank;
        const retry = "__ArenaRetry" + rank;
        source(can, [
            "__ArenaAvailable" + (index + 1),
            "InArenaPvp", "__ArenaListAnchor",
        ]);
        const aim = "__ArenaAim" + rank;
        assert.equal(recognition[aim].custom_recognition, "ArenaOpponentAim");
        source(retry, [aim, "__ArenaUnselectedList"]);
        assert.equal(recognition[retry].box_index, 0);
        const pick = "__Arena" + rank;
        const check = "__ArenaCheck" + rank;
        const wait = "__ArenaWait" + rank;
        const confirmed = [...prefix, ...checks];
        const pending = [...confirmed, wait, pick];
        // 已经选中或刚出现金边时，只能核对结果，不能再次点选。
        for (const [name, conditions, next] of [
            ["__ArenaChosen" + rank, [ready], confirmed],
            ["__ArenaTarget" + rank, [aim, "__ArenaUnselectedList"], pending],
            [wait, [visible], confirmed],
        ]) {
            const node = flow[name];
            assert.equal(node.recognition, "And", name);
            assert.deepEqual(node.all_of, conditions, name);
            assert.deepEqual(node.next, next, name);
            assert.equal(node.action, undefined, name);
            assert.equal(node.on_error, undefined, name);
            assert.deepEqual(node.anchor, name === "__ArenaTarget" + rank ? {ArenaSelectedRow: pick} : undefined, name);
        }
        assert.equal(flow[wait].box_index ?? 0, 0);
        assert.deepEqual(flow[pick + "Source"].all_of, [retry]);
        assert.deepEqual(flow[pick].next, pending);
        assert.deepEqual(flow[check + "Source"].all_of, [ready]);
        assert.equal(flow[check].anchor.ArenaDefeat, "__ArenaAfter" + rank);
        assert.deepEqual(flow["__ArenaAfter" + rank].all_of, [
            "__ArenaListAnchor", {recognition: "Or", any_of: ["__ArenaRed" + (index + 1), "__ArenaUnselectedList"]},
        ]);
        assert.deepEqual(flow[check].next, [...prefix, "__ArenaFlagOffer", "[Anchor]ArenaPrepare", check]);
    }
    for (const mode of ["Npc", "Pvp"]) {
        const entry = flow["Arena" + mode];
        assert.equal(entry.anchor.ArenaResume, "Arena" + mode);
        assert.deepEqual(entry.next.slice(prefix.length), ["[Anchor]ArenaExit", ...(mode === "Pvp" ? ["[Anchor]ArenaRefreshResume"] : []), "__Arena" + mode + "List"]);
    }
    const first = flow.__ArenaNpcStart.next;
    first.splice(1, 1);
    assert.deepEqual(JSON.parse(expand(JSON.stringify(flow), rule).source).__ArenaNpcStart.next.slice(0, 6), prefix);
    first.splice(2, 0, rule.interrupt);
    assert.throws(() => expand(JSON.stringify(flow), rule), /冲突/);
});

test("竞技场购旗仅接受唯一选中且报价完整的货币，双亮和双暗不购买、切换或取消", () => {
    const flow = readPipeline("Arena");
    const rec = resource("Arena/Recognition");
    for (const [name, x] of [["__ArenaFriendSelected", 377], ["__ArenaSkySelected", 665]]) {
        const mark = rec[name];
        assert.equal(mark.recognition, "ColorMatch");
        assert.deepEqual(mark.roi, [x, 303, 237, 13]);
        assert.equal(mark.method, 40);
        assert.deepEqual(mark.lower, [18, 30, 155]);
        assert.deepEqual(mark.upper, [42, 170, 255]);
        assert.equal(mark.count, 210);
    }
    const friend = rec.__ArenaFriendOffer;
    assert.equal(friend.recognition, "And");
    assert.equal(friend.box_index, 1);
    assert.deepEqual(friend.all_of[0], business("ArenaFriendCurrency"));
    assert.deepEqual(friend.all_of.slice(1).map(item => item.template), ["Arena/Heart.png", "Arena/Five.png"]);
    assert.equal(rec.__ArenaSkyOffer.recognition, "And");
    assert.deepEqual(rec.__ArenaSkyOffer.all_of.map(item => item.template), ["Arena/Stone.png", "Arena/Five.png"]);
    assert.deepEqual(rec.__ArenaOnlySky, {
        recognition: "And", all_of: ["__ArenaSkySelected", business("ArenaSkyCurrency")],
    });
    assert.deepEqual(rec.__ArenaSingleOffer, {recognition: "Or", any_of: ["__ArenaFriendOffer", "__ArenaOnlySky"]});
    assert.deepEqual(flow.__ArenaSkyReadySource.all_of, ["__ArenaOnlySky", "__ArenaFlagDialog"]);
    assert.equal(flow.__ArenaCancelFlagsSource.all_of.at(-1), "__ArenaSingleOffer");
});

test("竞技场优先友情点和免费刷新，用户次数只绑定外层购买和刷新节点", () => {
    const flow = readPipeline("Arena");
    const {option} = JSON.parse(readFileSync(new URL("../../assets/tasks/Arena.json", import.meta.url), "utf8"));
    assert.deepEqual(flow.__ArenaFlagOffer.next.slice(6), [
        "__ArenaBuyFriendship", "__ArenaSkyReady", "__ArenaSelectSky", "__ArenaCancelFlags",
    ]);
    assert.deepEqual(flow.__ArenaSkyReady.next.slice(6), ["__ArenaBuySky", "__ArenaCancelFlags"]);
    assert.deepEqual(flow.__ArenaPvpList.next.at(-1), "__ArenaRefresh");
    assert.deepEqual(flow.__ArenaRefresh.next.slice(6), ["__ArenaRefreshWatch"]);
    assert.deepEqual(flow.__ArenaBuyFriendshipSource.all_of.slice(0, 2), ["__ArenaFlagDialog", "__ArenaFriendOffer"]);
    assert.deepEqual(flow.__ArenaBuySkySource.all_of.slice(0, 2), ["__ArenaFlagDialog", "__ArenaOnlySky"]);
    const rec = resource("Arena/Recognition");
    assert.equal(rec.__ArenaRefreshConfirm.custom_recognition, "ArenaRefreshDialog");
    for (const [key, text] of [["Title", "更新交战对手"], ["Free", "免费"], ["OK", "确认"]]) {
        assert.deepEqual(rec["__ArenaRefresh" + key + "Text"].expected, ["^" + text + "$"]);
    }
    assert.equal(flow.__ArenaBuyFriendship.max_hit, 1);
    assert.equal(flow.__ArenaRefreshFree.max_hit, undefined);
    assert.equal(option.ArenaGoldLimit.pipeline_override.__ArenaRefreshGold.attach.limit, "{Count}");
    assert.equal(flow.__ArenaRefreshGold.attach.limit, Number(option.ArenaGoldLimit.inputs[0].default));
    assert.equal(flow.__ArenaRefreshGold.max_hit, undefined);
    for (const [key, node] of [["ArenaSkyLimit", "__ArenaBuySky"]]) {
        assert.equal(option[key].pipeline_override[node].max_hit, "{Count}");
        assert.equal(flow[node].max_hit, Number(option[key].inputs[0].default));
    }
    assert.equal(flow.__ArenaMissingHeroConfirmSource.all_of[0], "InBattleMissingHero");
    assert.equal(flow.__ArenaEquipConfirmSource.all_of[0], "InBattleUnequippedHero");
    for (const buy of [flow.__ArenaBuySky, flow.__ArenaBuyFriendship]) {
        assert.deepEqual(buy.next.slice(-2), ["[Anchor]ArenaPrepare", "[Anchor]ArenaPick"]);
    }
});

const battleButtons = {
    EpisodeStart: "EpisodeReady",
    EpisodeConfirmMissingHero: "InBattleMissingHero",
    EpisodeConfirmEquipment: "InBattleUnequippedHero",
    EpisodeAcceptWarning: "EpisodePowerWarning",
};

test("次元原步骤和补点同源，已选观察与招募搜索不触发额外输入", () => {
    const flow = resource("DimensionalExploration/Flow");
    assert.deepEqual(flow.__ExplorePending, {recognition: "Custom", custom_recognition: "ExploreTarget"});
    const business = {};
    for (const file of Object.keys(repeatRisks)) {
        if (file.startsWith("DimensionalExploration/") && !file.endsWith("/Lobby")) Object.assign(business, resource(file));
    }
    let inputs = 0;
    for (const [name, node] of Object.entries(business)) {
        if (!riskByNode.has(name)) continue;
        inputs++;
        assert.equal(node.custom_action, "RepeatUntilNotFoundAction", name);
        assert.deepEqual(node.custom_action_param, {
            custom_action: "ExploreVerify", ...riskParam(name), wait_node: "__ExplorePending", retry_node: "__ExplorePending",
            input_after: [], input_identity: true, total_ms: Math.min(node.timeout, 30000),
        }, name);
        if (node.next.includes("[JumpBack]__ExploreObserveLoot")) {
            for (const next of node.next.filter((key) => riskByNode.has(key))) {
                assert.deepEqual(business[next].on_error, ["__ExploreResumeLoot", "FailedNode"], next);
            }
        }
    }
    assert.equal(inputs, 65);
    for (const suffix of ["SelectedLoot", "SelectedRank", "ScrollForward", "ScrollBack"]) {
        assert.equal(business["__Explore" + suffix].custom_action, "ExploreVerify");
    }
    const slide = resource("DimensionalExploration/Lobby").__ExploreScrollStages;
    assert.equal(slide.max_hit, 3);
    assert.equal(slide.custom_action_param.action, "Swipe");
    assert.deepEqual(slide.custom_action_param.input_after, []);
    assert.deepEqual(slide.custom_action_param.action_param, {begin: [902, 122], end: [902, 535], duration: 360});
});

test("次元商店先检查奖励与余额，再允许复核原窗补点", () => {
    const shop = resource("DimensionalExploration/Shop");
    assert.deepEqual(shop.__ExploreBuy.next, [
        "SceneLoginRequired", "[JumpBack]SceneWaitNetworkExit", "__ExploreDateRelogin", "__ExploreDate", "[JumpBack]SceneHandleCommonPopup",
        "__ExploreClosePurchase", "__ExploreSupplyPopup", "__ExploreCloseLoot", "__ExploreExitShop", "__ExploreCheckBalance",
    ]);
    assert.equal(shop.__ExploreBuy.timeout, 30000);
    assert.equal(shop.__ExploreBuy.custom_recognition, "ExploreTarget");
    for (const action of [shop.__ExploreBuy, shop.__ExploreCancelPurchase]) {
        assert.equal(action.custom_action, "RepeatUntilNotFoundAction");
        assert.equal(action.custom_action_param.custom_action, "ExploreVerify");
        assert.equal(action.custom_action_param.input_identity, true);
        assert.equal(action.custom_action_param.total_ms, 30000);
        assert.equal(action.custom_action_param.retry_node, "__ExplorePending");
    }
    assert.ok(!shop.__ExploreCancelPurchase.next.includes("__ExploreCancelPurchase"));
    assert.ok(!shop.__ExploreClosePurchase.next.includes("__ExploreBuy"));
    assert.ok(!shop.__ExploreCheckBalance.next.includes("__ExploreBuy"));
});

test("主线开战和三种提示各复核原按钮，单项至多三击，报错转入只读等待", () => {
    const episode = {...resource("EpisodePush/Push"), ...resource("EpisodePush/Battle")};
    for (const name of ["__EpisodeWaitSupport", "__EpisodeWaitTeam"]) {
        assert.equal(episode[name].next.at(-1), "EpisodeStart");
        assert.ok(!episode[name].next.includes("EpisodeNoEnergy"));
    }
    const ready = resource("EpisodePush/Recognition").EpisodeReady;
    assert.equal(ready.box_index ?? 0, 0);
    assert.equal(ready.all_of[0], "EpisodeStartLabel");
    assert.equal(resource("EpisodePush/Recognition").EpisodeEnergy, undefined);
    for (const [name, button] of Object.entries(battleButtons)) {
        const ready = episode[`__${name}Ready`];
        assert.deepEqual(ready, {
            recognition: "And", all_of: [button],
            ...(name === "EpisodeStart" || name === "EpisodeAcceptWarning" ? {box_index: 0} : {}),
        }, name);
        const node = episode[name];
        assert.equal(node.recognition, "Custom", name);
        assert.equal(node.custom_recognition, "EpisodeSubmitStable", name);
        const retry = "__" + name + "Retry";
        assert.equal(node.custom_action, "RepeatUntilNotFoundAction", name);
        assert.deepEqual(node.custom_action_param, {
            action: "Click", wait_node: retry, retry_node: retry, ...riskParam(name), total_ms: 20000, input_after: ["EpisodeAdvanced"], input_resume: "EpisodeSeek",
        });
        assert.equal(episode[retry].custom_recognition, "EpisodeSubmitStable");
        assert.equal(node.target, undefined, name);
        assert.equal(node.target_offset, undefined, name);
        assert.equal(node.repeat ?? 1, 1, name);
        assert.equal(node.max_hit, undefined, name);
        assert.deepEqual(node.anchor, undefined, name);
        assert.deepEqual(node.next, ["__EpisodeAwaitStart"]);
        assert.deepEqual(node.on_error, ["__EpisodeRecheckStart"]);
        assert.deepEqual(resource("EpisodePush/Push").__EpisodeRecheckStart.next, node.next);
    }
});

test("主线战前先核战果和进展，胜利复核丢帧不代按，进入战场后不再回到战前", () => {
    const battle = resource("EpisodePush/Battle");
    const {start, receipt} = modules.EpisodePush.stages;
    const deadline = "__EpisodeSubmitExpired";
    const date = "__EpisodeDateSubmitted";
    const result = ["EpisodeDefeatStop", "__EpisodeCheckVictory", "__EpisodeInCombat"];
    const tutorial = "[JumpBack]SceneSkipTutorial";
    assert.deepEqual(start, {nodes: ["__EpisodeAwaitStart"], beforePopup: [...result, deadline, tutorial], date});
    assert.deepEqual(receipt, {nodes: ["__EpisodeAwaitReceipt"], popup: false, date});
    const outcomes = ["SceneLoginRequired", network, date + "Relogin", date, ...result, deadline];
    assert.deepEqual(battle.__EpisodeAwaitReceipt.next, outcomes);
    assert.deepEqual(battle.__EpisodeAwaitStart.next, [
        "SceneLoginRequired", network, date, ...result, deadline, tutorial, "[JumpBack]SceneHandleCommonPopup",
        "[JumpBack]SceneCloseBuffEffects", "[JumpBack]SceneCloseStoryReward", "[JumpBack]SceneCloseClickNotice", "__EpisodeTitle", "__EpisodeIntro",
        "EpisodeConfirmMissingHero", "EpisodeConfirmEquipment", "EpisodeAcceptWarning", "EpisodeStart",
    ]);
    assert.deepEqual(battle.__EpisodeDeadlineCheck.next, [deadline, "FailedNode"]);
    assert.equal(battle.__EpisodeDeadlineCheck.action, undefined);
    assert.equal(battle[deadline].recognition, "Custom");
    assert.equal(battle[deadline].custom_recognition, "EpisodeSubmitExpired");
    assert.deepEqual(battle[deadline].next, ["[Anchor]EpisodeExpiredRecovery", "FailedNode"]);
    checkRoundSource(battle.EpisodeVictoryCandidate, "__EpisodeVictoryCandidateSource");
    assert.deepEqual(battle.EpisodeDefeatStop.next.slice(-2), ["__EpisodeDefeatTitle", "EpisodeReturnHome"]);
    checkRoundSource(battle.EpisodeDefeatStop, "__EpisodeDefeatStopSource");
    assert.deepEqual(battle.__EpisodeDefeatStopSource.all_of, ["EpisodeFailed"]);
    assert.deepEqual(battle.__EpisodeVictoryCandidateSource.all_of, ["EpisodeClear"]);
    assert.deepEqual(battle.__EpisodeCheckVictory.all_of, ["__EpisodeVictoryCandidateSource"]);
    assert.deepEqual(battle.__EpisodeCheckVictory.next, [
        "SceneLoginRequired", "EpisodeVictoryConfirmed", deadline, "__EpisodeAwaitReceipt",
    ]);
    assert.deepEqual(battle.__EpisodeInCombat.all_of, ["EpisodeCombatVisible"]);
    checkRoundSource(battle.__EpisodeIntro, {
        recognition: "Or", any_of: ["EpisodeWaitDialogue", "__EpisodeConfirmStorySource", "__EpisodeSkipStoryVisible", "__EpisodeVideoObserved"],
    });
    for (const name of ["__EpisodeInCombat", "__EpisodeIntro"]) {
        assert.deepEqual(battle[name].next, ["EpisodeWaitBattleResult"]);
    }
    for (const name of [
        ...start.nodes, ...receipt.nodes, deadline, "__EpisodeCheckVictory", "__EpisodeInCombat", "__EpisodeIntro",
    ]) {
        assert.equal(battle[name].action, undefined, name);
        // 框架与业务的 20 秒时限可能在相邻两帧到期，只让正常等待复核原截止。
        const expected = name === "__EpisodeAwaitStart" ? ["__EpisodeDeadlineCheck"] : undefined;
        assert.deepEqual(battle[name].on_error, expected, name);
    }
    assert.equal(battle.__EpisodeProgressVisible.recognition, "Or");
    assert.deepEqual(battle.__EpisodeProgressVisible.any_of, [
        "EpisodeClear", "EpisodeFailed", "EpisodeCombatVisible", "EpisodeStoryPrompt", "EpisodeStorySkip",
        "EpisodeVideoHint", "EpisodeVideoDownload", "EpisodeEnergyTitle", "EpisodeWaitDialogue", "InSkippableTutorial",
    ]);
    assert.deepEqual(battle.EpisodeWaitBattleResult.next, [
        "SceneLoginRequired", network, "[Anchor]EpisodeDatePending", date, tutorial, "EpisodeDefeatStop",
        "EpisodeVictoryCandidate", "EpisodeGoldCandidate", "[JumpBack]SceneHandleCommonPopup",
        "[JumpBack]SceneCloseBuffEffects", "[JumpBack]SceneCloseStoryReward", "__EpisodeTitle", "[JumpBack]EpisodeConfirmStory",
        "[JumpBack]EpisodeSkipStory", "[Anchor]EpisodeStarterAuto", "EpisodeSetSpeed", "EpisodeSetAuto",
        "[Anchor]EpisodeStarterTurn", "[JumpBack]__EpisodeCombatReturn",
        "[JumpBack]SceneCloseClickNotice", "[JumpBack]EpisodeWaitDialogue", "[JumpBack]EpisodeVideoHold",
    ]);
});

test("体力免费卡只按原商品复核，冷却或奖励出现后禁止补领，迟到奖励优先", () => {
    const energy = readPipeline("ShopEnergy");
    const sources = resource("ShopEnergy/FlowSources");
    for (const name of ["__ShopEnergyFree", "__ShopEnergyCloseReward"]) {
        assert.equal(energy[name].custom_action, "RepeatUntilNotFoundAction");
        assert.equal(energy[name].repeat ?? 1, 1);
        assert.equal(energy[name].on_error, undefined);
        assert.ok(energy[name].next.includes("[JumpBack]SceneWaitNetworkExit"));
        assert.equal(energy[name].max_hit, undefined);
    }
    const free = energy.__ShopEnergyFree;
    checkRepeat(free, "__ShopEnergyFree", "__ShopEnergyFree", "__ShopEnergyFree", 0, [], undefined, "__ShopEnergyUnconfirmedDate");
    assert.deepEqual(energy.__ShopEnergyCloseReward.custom_action_param, {
        action: "Click", wait_node: "__ShopEnergyCloseReward", retry_node: "__ShopEnergyCloseReward",
        ...riskParam("__ShopEnergyCloseReward"), input_after: [], input_resume: "__ShopEnergyDate",
    });
    const source = sources.__ShopEnergyFreeSource;
    const [title, card, button] = source.all_of;
    assert.equal(source.recognition, "And");
    assert.equal(source.box_index, 2);
    assert.deepEqual(title.expected, ["^普琳每日免费商品$"]);
    assert.equal(card.custom_recognition, "ShopGrid");
    assert.equal(card.roi, title.sub_name);
    assert.equal(button.roi, card.sub_name);
    assert.deepEqual(button.expected, ["^免费$"]);
    assert.deepEqual(source.all_of.slice(3), [
        "__ShopEnergyGeneral",
        business("ShopEnergyFreeOffer"),
    ]);
    const stage = modules.ShopEnergy.stages.free;
    assert.deepEqual(stage.nodes, ["__ShopEnergyFree", "__ShopEnergyFreeUnavailable"]);
    assert.equal(stage.date, "__ShopEnergyUnconfirmedDate");
    const wait = [...businessWait(stage.date), "__ShopEnergyCloseReward"];
    assert.deepEqual(free.next, [...wait, "__ShopEnergyFreeUnavailable"]);
    const unavailable = energy.__ShopEnergyFreeUnavailable;
    assert.equal(unavailable.recognition, "And");
    assert.deepEqual(unavailable.all_of, [
        "__ShopEnergyFreeSoldSource",
    ]);
    assert.equal(unavailable.action, undefined);
    assert.equal(unavailable.on_error, undefined);
    assert.deepEqual(unavailable.next, [...wait, "__ShopEnergyFindFriendship"]);
    assert.deepEqual(energy.__ShopEnergyFreeSold.all_of, ["__ShopEnergyFreeSoldSource"]);
    const [soldTitle, soldCard, cooldown, ...guards] = sources.__ShopEnergyFreeSoldSource.all_of;
    assert.deepEqual(soldTitle, title);
    assert.deepEqual(soldCard, card);
    assert.equal(cooldown.recognition, "OCR");
    assert.equal(cooldown.roi, card.sub_name);
    assert.deepEqual(cooldown.expected, ["^[0-9]+(?:小时|分钟|秒)后可购买$"]);
    assert.deepEqual(guards, ["__ShopEnergyGeneral"]);
    assert.deepEqual(energy[stage.date].custom_action_param.sub, ["SceneWaitDateHome"]);
    assert.deepEqual(energy[stage.date].next, ["__ShopEnergyStart"]);
    assert.equal(sources.__ShopEnergyCloseRewardSource.all_of[1], "__ShopEnergyReward");
});

test("体力选货和调量遇到日切回厅重进，重新识别当前可购买数量", () => {
    const flow = readPipeline("ShopEnergy");
    const select = modules.ShopEnergy.stages.select;
    const choices = {
        __ShopEnergyFriendship: ["__ShopEnergyBuyFriendship"],
        __ShopEnergyOpenThree: ["__ShopEnergyMax", "__ShopEnergyBuySingle"],
        __ShopEnergyOpenTwo: ["__ShopEnergyPlus", "__ShopEnergyBuySingle"],
        __ShopEnergyOpenOne: ["__ShopEnergyBuyOne", "__ShopEnergyBuySingle"],
        __ShopEnergyMax: ["__ShopEnergyBuyMax"],
        __ShopEnergyPlus: ["__ShopEnergyBuyTwo"],
    };
    assert.equal(select.date, "__ShopEnergyUnconfirmedDate");
    assert.deepEqual(select.nodes, Object.keys(choices));
    for (const [name, targets] of Object.entries(choices)) {
        assert.equal(flow[name].custom_action, "RepeatUntilFoundAction", name);
        const params = flow[name].custom_action_param;
        assert.equal(params.action_param.target_method, "Center", name);
        assert.deepEqual(params.wait_nodes.slice(0, targets.length), targets.map(t => t + "Source"), name);
        assert.equal(params.retry_node, name);
        const checks = resource("ShopEnergy/FlowSources")[name + "Source"].all_of;
        assert.ok(flow[name].next.includes("[JumpBack]SceneWaitNetworkExit"), name);
        if (name === "__ShopEnergyMax" || name === "__ShopEnergyPlus") {
            assert.equal(checks[1], "__ShopEnergySingle");
            assert.deepEqual(checks[2].expected, ["^1/[23]$"]);
        }
        assert.equal(flow[name].repeat ?? 1, 1, name);
        assert.deepEqual(flow[name].next, [...businessWait(select.date), ...targets], name);
        assert.equal(flow[name].on_error, undefined, name);
    }
});

test("体力付款核实商品、币种、价格和份数，单份兼容两种弹窗", () => {
    const sources = resource("ShopEnergy/FlowSources");
    const rec = resource("ShopEnergy/Recognition");
    const small = "__ShopEnergySmallDialog";
    const large = "__ShopEnergyLargeDialog";
    for (const key of [small, large]) {
        assert.deepEqual(rec[key].all_of[0].expected, ["^购买$"]);
        assert.deepEqual(rec[key].all_of[2].expected, ["^40\\s*点行动力$"]);
        assert.equal(rec[key].all_of.length, key === small ? 3 : 4);
    }
    const [smallSingle, largeSingle] = sources.__ShopEnergyBuySingleSource.any_of;
    const checkPrice = (parts, dialog, price, quantity) => {
        assert.equal(parts[0], dialog);
        assert.deepEqual(parts[1].expected, [price]);
        assert.deepEqual(parts[2].expected, [quantity]);
    };
    const friend = sources.__ShopEnergyBuyFriendshipSource.all_of;
    assert.equal(friend[0], small);
    assert.deepEqual(friend[1].lower, [30, 95, 112]);
    assert.deepEqual(friend[2].expected, ["^100$"]);
    assert.equal(smallSingle.all_of[0], small);
    assert.deepEqual(smallSingle.all_of[1].lower, [0, 110, 123]);
    assert.deepEqual(smallSingle.all_of[1], {
        ...rec[large].all_of[3], roi: [592, 481, 53, 49],
    });
    assert.deepEqual(smallSingle.all_of[2].expected, ["^30$"]);
    assert.equal(largeSingle.all_of[0], "__ShopEnergySingle");
    assert.deepEqual(largeSingle.all_of[1].expected, ["^1/1$"]);
    assert.deepEqual(sources.__ShopEnergyBuyOneSource.all_of, ["__ShopEnergySingle"]);
    checkPrice(rec.__ShopEnergySingle.all_of, large, "^30$", "^1/[123]$");
    checkPrice(sources.__ShopEnergyBuyTwoSource.all_of, large, "^60$", "^2/[23]$");
    const [dialog, max] = sources.__ShopEnergyBuyMaxSource.all_of;
    assert.equal(dialog, large);
    assert.deepEqual(max.any_of.map((v) => v.all_of.map((item) => item.expected)), [
        [["^90$"], ["^3/3$"]], [["^60$"], ["^2/2$"]],
    ]);
    assert.deepEqual(rec.__ShopEnergyActionReward.all_of[1].expected, ["^行动力$"]);
});

test("秘密商店仅找红装时原地停止，开启购买时标记上屏红装并在扫完后回看", () => {
    const flow = readPipeline("SecretShop");
    const {option} = JSON.parse(readFileSync(new URL("../../assets/tasks/SecretShop.json", import.meta.url), "utf8"));
    const stop = flow.__SecretShopStopRed;
    const mark = flow.__SecretShopMarkRed;
    checkRoundSource(stop, "__SecretShopRed");
    checkRoundSource(mark, "__SecretShopRedAbove");
    assert.equal(stop.action, undefined);
    assert.equal(stop.next, undefined);
    assert.equal(stop.enabled, false);
    assert.equal(mark.enabled, false);
    assert.equal(option.SecretShopRed.default_case, "Ignore");
    assert.deepEqual(option.SecretShopRed.cases.map(c => c.name), ["Ignore", "Stop"]);
    for (const {name, pipeline_override} of option.SecretShopRed.cases) {
        assert.deepEqual(pipeline_override, {
            __SecretShopMarkRed: {enabled: name === "Stop"},
            __SecretShopStopRed: {enabled: name === "Stop"},
            ...(name === "Stop" ? {SecretShopStart: {next: ["__SecretShopPrepare"]}} : {}),
        });
    }
    assert.equal(flow.SecretShop.anchor.SecretShopTopRed, "__SecretShopStopRed");
    assert.equal(flow.SecretShopStart.next, undefined);
    assert.deepEqual(flow.__SecretShopPrepare.next, ["SecretShop"]);
    const items = option.SecretShopItems;
    assert.equal(items.type, "checkbox");
    assert.deepEqual(items.default_case, ["Book", "Medal", "Points"]);
    assert.deepEqual(items.cases.map(c => c.name), items.default_case);
    for (const {name, pipeline_override} of items.cases) {
        const key = `__SecretShop${name}Buy`;
        assert.equal(flow[key].enabled, false);
        assert.deepEqual(pipeline_override, {
            SecretShop: {anchor: {SecretShopTopRed: "__SecretShopMarkRed", SecretShopAfterDate: "__SecretShopInactive"}},
            [key]: {enabled: true},
            SecretShopStart: {next: ["__SecretShopPrepare"]},
        });
    }
    for (const top of [flow.__SecretShopTopReady, flow.__SecretShopFresh]) {
        assert.equal(top.anchor.SecretShopReturnToRed, "__SecretShopStopRed");
        assert.deepEqual(top.next.slice(-2), ["[Anchor]SecretShopTopRed", "__SecretShopSlide"]);
    }
    assert.equal(mark.anchor.SecretShopReturnToRed, "__SecretShopShowRed");
    assert.equal(mark.next.at(-1), "__SecretShopSlide");
    assert.deepEqual(flow.__SecretShopBottomReady.next.slice(-4), [
        "[Anchor]SecretShopReturnToRed", "[Anchor]SecretShopPendingRefresh", "__SecretShopRefresh", "__SecretShopFinish",
    ]);
    assert.equal(flow.__SecretShopShowRed.next.at(-1), "__SecretShopRedAbove");
});

test("秘密商店按货架可购标记和付款图标定位，复核数量与亮度，付款只认同行售罄，刷新只认新货架", () => {
    const secret = readPipeline("SecretShop");
    const items = resource("SecretShop/Items");
    const rec = resource("SecretShop/Recognition");
    const {option} = JSON.parse(readFileSync(new URL("../../assets/tasks/SecretShop.json", import.meta.url), "utf8"));
    const date = shop.stages.submitted?.date;
    assert.equal(date, "__SecretShopUnconfirmedDate");
    assert.deepEqual(secret[date].custom_action_param.sub, ["SceneWaitDateHome", "__SecretShopResetAfterDate"]);
    assert.deepEqual(secret[date].next, ["SecretShop"]);
    const purchase = shop.stages.purchase;
    assert.equal(purchase.date, "__SecretShopDateExitPurchase");
    assert.deepEqual(secret[purchase.date].custom_action_param.sub, ["SceneWaitDateHome"]);
    assert.equal(secret[purchase.date].next, undefined);
    assert.equal(secret[purchase.date].anchor.SecretShopAfterDate, "SecretShop");
    assert.equal(secret.__SecretShopInactive.enabled, false);
    assert.equal(secret.__SecretShopPrepare.anchor.SecretShopPendingRefresh, "__SecretShopInactive");
    assert.equal(secret.SecretShop.anchor.SecretShopAfterDate, "__SecretShopInactive");
    assert.ok(!Object.hasOwn(secret.SecretShop.anchor, "SecretShopPendingRefresh"));
    assert.equal(shop.stages.resume.beforeDate, "[Anchor]SecretShopAfterDate");
    for (const name of shop.stages.resume.nodes) assert.equal(secret[name].next[3], shop.stages.resume.beforeDate);
    assert.doesNotMatch(JSON.stringify(secret), /SecretShopResumeScan/);
    const open = secret.__SecretShopOpenRefresh;
    const sources = resource("SecretShop/FlowSources");
    assert.equal(open.target, undefined);
    assert.equal(open.custom_action_param.wait_nodes[0], "__SecretShopRefreshQuestion");
    assert.equal(resource("SecretShop/Recognition").__SecretShopRefreshDialog.all_of[0], "__SecretShopRefreshQuestion");
    assert.deepEqual(sources.__SecretShopUpdateEvidence.all_of, ["__SecretShopUpdateText", "__SecretShopBottomFirstCoin"]);
    function checkShopClick(name) {
        const node = secret[name];
        const source = sources[name + "Source"];
        if (name.endsWith("Buy") || name === "__SecretShopOpenRefresh") {
            assert.equal(node.custom_action, "RepeatUntilFoundAction");
            assert.equal(node.custom_action_param.action, "Click");
            assert.equal(node.custom_action_param.retry_node, name);
        } else {
            assert.equal(node.custom_action, "RepeatUntilNotFoundAction", name);
            assert.equal(node.custom_action_param.action, "Click");
            assert.equal(node.custom_action_param.retry_node, name);
            assert.equal(node.custom_action_param.wait_node, name);
            assert.equal(node.custom_action_param.position_risk, "irreversible");
            assert.deepEqual(node.pre_wait_freezes, {time: 100, rate_limit: 100});
        }
        assert.equal(node.repeat ?? 1, 1);
        assert.deepEqual(node.all_of, source.all_of);
        assert.equal(node.box_index, source.box_index);
    }
    assert.deepEqual(sources.__SecretShopOfferPage.any_of, ["__SecretShopTop", "__SecretShopBottomLayout"]);
    for (const page of sources.__SecretShopOfferPage.any_of) {
        assert.equal(rec[page].all_of.at(-1), "__SecretShopShelf");
    }
    assert.deepEqual(sources.__SecretShopUpdateText.roi, [180, 630, 173, 57]);
    assert.deepEqual(rec.__SecretShopBottomFirstCoin.roi, [1068, 165, 38, 36]);
    checkShopClick("__SecretShopOpenRefresh");
    assert.equal(secret.__SecretShopRefresh.anchor.SecretShopPendingRefresh, "__SecretShopOpenRefresh");
    assert.equal(secret.__SecretShopConfirmRefresh.anchor.SecretShopPendingRefresh, "__SecretShopInactive");
    assert.deepEqual(sources.__SecretShopOpenRefreshSource.all_of, ["__SecretShopBottomLayout", "__SecretShopUpdate"]);
    assert.equal(sources.__SecretShopOpenRefreshSource.box_index, 1);
    assert.equal(resource("SecretShop/Recognition").__SecretShopBottomLayout.all_of[0], "__SecretShopBottomFirstCoin");
    assert.deepEqual(sources.__SecretShopUpdateText.expected, ["^立即更新$"]);
    assert.equal(sources.__SecretShopUpdate.box_index, 0);
    assert.deepEqual(sources.__SecretShopUpdate.all_of, [
        {recognition: "Custom", custom_recognition: "SecretShopSameBottom"},
    ]);
    assert.equal(open.repeat ?? 1, 1);
    assert.equal(open.on_error, undefined);
    assert.deepEqual(open.next, [...businessWait(date), "__SecretShopConfirmRefresh"]);
    const payments = ["__SecretShopBookPay", "__SecretShopMedalPay", "__SecretShopPointsPay"];
    assert.deepEqual(purchase.nodes.slice(-3), payments);
    assert.deepEqual(shop.stages.submitted.nodes, ["__SecretShopOpenRefresh", "__SecretShopConfirmRefresh"]);
    for (const name of [...payments, "__SecretShopConfirmRefresh"]) {
        checkShopClick(name);
        assert.equal(secret[name].max_hit, undefined);
        const result = name.endsWith("Pay") ? "__SecretShopPurchased" : "__SecretShopFresh";
        assert.deepEqual(secret[name].next, [...businessWait(name.endsWith("Pay") ? purchase.date : date), result]);
    }
    for (const [kind, quantity] of [
        ["Book", 5], ["Medal", 50], ["Points", 50],
    ]) {
        const key = "SecretShop" + kind;
        const buy = "__" + key + "Buy";
        const pay = "__" + key + "Pay";
        const dialog = "__" + key + "Dialog";
        for (const c of option.SecretShopItems.cases) {
            assert.equal(c.pipeline_override[buy]?.enabled ?? secret[buy].enabled, c.name === kind);
        }
        assert.equal(secret[buy].anchor, "SecretShopOffer");
        assert.ok(purchase.nodes.includes(buy));
        assert.equal(secret[buy].on_error, undefined);
        assert.deepEqual(secret[buy].next, [...businessWait(shop.stages.purchase.date), pay]);
        assert.deepEqual(sources[buy + "Source"].all_of, ["__" + key + "Offer"]);
        assert.deepEqual(sources[pay + "Source"].all_of, [dialog]);
        const offer = items["__" + key + "Offer"];
        const [rowIcon, available, price, buyBox] = offer.all_of;
        assert.equal(price.template, "SecretShop/Price" + kind + ".png");
        assert.equal(available.template, "SecretShop/Available.png");
        assert.equal(rowIcon.template, "SecretShop/Icon" + kind + ".png");
        const [x, y, w, h] = {Book: [567, 11, 69, 61], Medal: [570, 14, 61, 58], Points: [560, 5, 82, 82]}[kind];
        assert.deepEqual(rowIcon.roi, [x - 6, 88 + y, w + 12, 527 + h]);
        assert.equal(rowIcon.method, 10001);
        assert.equal(rowIcon.threshold, 0.9);
        assert.equal(available.roi, rowIcon.sub_name);
        assert.deepEqual(available.roi_offset, [1085 - x, 50 - y, 66 - w, 36 - h]);
        assert.equal(price.roi, rowIcon.sub_name);
        assert.deepEqual(price.roi_offset, [1116 - x, -6 - y, 125 - w, 42 - h]);
        assert.equal(price.threshold, 0.976);
        assert.equal(offer.all_of.length, 4);
        assert.equal(offer.box_index, 3);
        assert.deepEqual(buyBox, {recognition: "Custom", custom_recognition: "SecretShopOfferRow", roi: available.sub_name, roi_offset: [79, -1, 8, 1]});
        checkShopClick(buy);
        assert.equal(secret[buy].custom_action_param.wait_nodes[0], dialog);
        const [icon, payment, light, count, payBox] = items[dialog].all_of;
        assert.equal(icon.template, "SecretShop/PaymentIcon" + kind + ".png");
        assert.equal(icon.threshold, 0.95);
        assert.equal(payment, "__SecretShopPayment");
        assert.deepEqual(count.expected, ["^" + quantity + "$"]);
        assert.equal(items[dialog].box_index, 4);
        assert.deepEqual(payBox, {recognition: "DirectHit", roi: icon.sub_name, roi_offset: [284, 178, -17, -31]});
        assert.deepEqual(light, {
            recognition: "ColorMatch", roi: icon.sub_name, roi_offset: payBox.roi_offset,
            method: 6, lower: [200], upper: [255], count: 65,
        });
    }
    assert.equal(items.__SecretShopPayment.all_of[0].template, "SecretShop/Dialog.png");
    assert.equal(items.__SecretShopPayment.all_of.length, 1);
    assert.deepEqual(secret.__SecretShopPurchased.all_of, ["__SecretShopSold", "__SecretShopShelf"]);
    assert.equal(items.__SecretShopSold.roi, "[Anchor]SecretShopOffer");
    assert.equal(secret.__SecretShopPurchased.next, undefined);
    assert.deepEqual(sources.__SecretShopConfirmRefreshSource.all_of, ["__SecretShopRefreshDialog"]);
    assert.equal(rec.__SecretShopRefreshDialog.all_of.length, 2);
    assert.equal(rec.__SecretShopRefreshDialog.box_index, 1);
    assert.equal(rec.__SecretShopShelf.all_of.length, 1);
    assert.equal(rec.__SecretShopShelf.all_of[0].template, "SecretShop/Refresh.png");
    assert.deepEqual(secret.__SecretShopConfirmRefresh.anchor, {SecretShopPendingRefresh: "__SecretShopInactive"});
    assert.equal(secret.__SecretShopFresh.all_of[1].custom_recognition, "SecretShopStableTop");
    assert.equal(option.SecretShopTimes.pipeline_override.__SecretShopRefresh.max_hit, "{Count}");
    assert.equal(secret.__SecretShopRefresh.max_hit, 0);
    assert.deepEqual(secret.__SecretShopBottomReady.next.slice(-2), ["__SecretShopRefresh", "__SecretShopFinish"]);
    assert.deepEqual(secret.__SecretShopFinish.custom_action_param.sub, ["SceneAnyEnterHome"]);
});

test("秘密商店同批翻底最多三滑，未证到底停止，日切回店，确认刷新后新批从首滑开始", () => {
    const flow = readPipeline("SecretShop");
    const stage = shop.stages.slide;
    assert.deepEqual(flow.SecretShop.next.slice(-3), ["__SecretShopTopReady", "__SecretShopAtTop", "__SecretShopAlign"]);
    assert.deepEqual(flow.__SecretShopAtTop.all_of, ["__SecretShopTop"]);
    assert.equal(flow.__SecretShopAtTop.next.at(-1), "__SecretShopTopReady");
    assert.deepEqual(flow.__SecretShopTopReady.all_of, [
        "__SecretShopTop", {recognition: "Custom", custom_recognition: "SecretShopStableTop"},
    ]);
    const slides = ["__SecretShopSlide", "__SecretShopRetrySlide", "__SecretShopLastSlide"];
    const checks = ["__SecretShopRecheckSlide", "__SecretShopRecheckRetrySlide", "__SecretShopRecheckLastSlide"];
    assert.deepEqual(stage.nodes, [...slides, ...checks]);
    assert.equal(stage.date, "__SecretShopUnconfirmedDate");
    const bottom = [...businessWait(stage.date), "__SecretShopBottomReady"];
    const reset = ["__SecretShopResetAfterDate", "__SecretShopBottomReady"];
    for (const name of reset) {
        assert.equal(flow[name].custom_action, "ClearHitCount");
        assert.deepEqual(flow[name].custom_action_param, {nodes: slides, strict: true});
    }
    for (const [name, node] of Object.entries(flow)) {
        if (node.custom_action === "ClearHitCount" && node.custom_action_param.nodes.some(n => slides.includes(n))) {
            assert.ok(reset.includes(name), name);
        }
    }
    assert.deepEqual(flow.__SecretShopBottomReady.all_of, [
        "__SecretShopBottomLayout", {recognition: "Custom", custom_recognition: "SecretShopStableBottom"},
    ]);
    for (const [i, name] of slides.entries()) {
        const slide = flow[name];
        assert.equal(slide.action, "Swipe", name);
        assert.equal(slide.repeat ?? 1, 1, name);
        assert.deepEqual(slide.next, bottom, name);
        assert.deepEqual(slide.on_error, [checks[i]], name);
        const check = flow[checks[i]];
        assert.equal(check.action ?? "DoNothing", "DoNothing", checks[i]);
        assert.equal(check.on_error, undefined, checks[i]);
        const retry = i + 1 < slides.length ? [slides[i + 1]] : [];
        assert.deepEqual(check.next, [...bottom, ...retry, retry.length ? "__SecretShopSlideFailed" : "FailedNode"], checks[i]);
    }
    const failed = flow.__SecretShopSlideFailed;
    assert.ok(shop.skip.includes("__SecretShopSlideFailed"));
    assert.equal(failed.recognition, "DirectHit");
    assert.equal(failed.action, undefined);
    assert.equal(failed.on_error, undefined);
    assert.deepEqual(failed.next, ["FailedNode"]);
    assert.doesNotMatch(JSON.stringify([flow, shop]), /__SecretShop(?:Reenter|Restart)/);
    const fresh = flow.__SecretShopFresh;
    assert.equal(fresh.custom_action, "ClearHitCount");
    assert.deepEqual(fresh.custom_action_param, {nodes: ["SceneBusinessRestart"], strict: true});
    assert.equal(fresh.all_of[0], "__SecretShopTop");
    assert.deepEqual(fresh.next, flow.__SecretShopTopReady.next);
    assert.equal(fresh.next.at(-1), slides[0]);
    assert.equal(flow.__SecretShopSlide.custom_recognition, "SecretShopRememberRows");
    for (const name of ["__SecretShopAlign", "__SecretShopShowRed"]) {
        assert.deepEqual(flow[name].next.slice(0, 5), businessWait(shop.date));
    }
    const altered = structuredClone(flow);
    altered.__SecretShopRecheckLastSlide.next[2] = shop.date;
    assert.throws(() => expand(JSON.stringify(altered), shop), /__SecretShopRecheckLastSlide.*冲突/);
});

test("主线执行即连续推进并跳过教学，剧情补点不重复确认，缘分只在剧情或战后处理", () => {
    const {task} = JSON.parse(readFileSync(new URL("../../assets/tasks/EpisodePush.json", import.meta.url), "utf8"));
    const override = task[0].pipeline_override;
    const nav = resource("Interface/SceneNavigation");
    const push = resource("EpisodePush/Push");
    const battle = resource("EpisodePush/Battle");
    assert.equal(task[0].default_check, false);
    assert.equal(nav.SceneSkipTutorial.enabled, false);
    assert.equal(override.SceneSkipTutorial.enabled, true);
    assert.equal(override.EpisodeTutorialStop.enabled, false);
    assert.equal(override.EpisodePreview.enabled, false);
    assert.equal(override.EpisodeReadStory.enabled, true);
    assert.equal(override.EpisodePrepare.enabled, true);
    checkSceneInput(nav.SceneSkipTutorial, "center", ["EpisodeAdvanced"]);
    assert.ok(nav.SceneEnterEpisode.next.includes("[JumpBack]SceneSkipTutorial"));
    assert.ok(
        resource("SceneManager/SceneNavigation").__ScenePrivateOpenEpisode.custom_action_param.wait_nodes.includes(
            "InSkippableTutorial",
        ),
    );
    assert.equal(battle.EpisodeSkipStory.custom_action, "RepeatUntilNotFoundAction");
    assert.deepEqual(battle.EpisodeSkipStory.custom_action_param, {
        action: "Click", wait_node: "__EpisodeSkipStoryVisible", retry_node: "EpisodeSkipStory",
        ...riskParam("EpisodeSkipStory"), input_after: ["EpisodeAdvanced", "EpisodeVictoryConfirmed", "__EpisodeCombatReturn"], input_resume: "EpisodeSeek",
    });
    checkRepeat(battle.EpisodeConfirmStory, "EpisodeConfirmStory", "EpisodeConfirmStory", "EpisodeConfirmStory", 0, ["EpisodeAdvanced", "EpisodeVictoryConfirmed", "__EpisodeCombatReturn"], undefined, "EpisodeSeek");
    const bond = resource("Interface/SceneRewards").SceneCloseBondUnlock;
    checkSceneInput(bond, "center", ["EpisodeAdvanced"]);
    const bondSource = resource("Interface/SceneRewards").SceneCloseBondUnlockSource;
    assert.equal(bondSource.box_index, 1);
    assert.deepEqual(bondSource.all_of, ["InBondUnlock", {
        recognition: "TemplateMatch", roi: [599, 499, 82, 32], template: "SceneManager/DialogOKLabel.png", threshold: 0.95,
    }]);
    assert.equal(bond.next.at(-1), "__ScenePrivateBondGone");
    for (const key of [
        "EpisodeStoryReturn",
        "EpisodeSettlement",
    ]) {
        assert.ok(push[key].next.includes("[JumpBack]SceneCloseBondUnlock"));
    }
    assert.ok(!resource("Interface/InScene/Rewards").InCommonPopup.any_of.includes("InBondUnlock"));
});

test("主线先处理回执再按正文区分开放通知，其他弹窗只在关卡推进后重置", () => {
    const push = resource("EpisodePush/Push");
    const close = resource("Interface/ClosePrompt");
    checkSceneInput(close.SceneCloseClickNotice, "notice", []);
    assert.equal(close.InFeatureUnlockNotice.recognition, "OCR");
    assert.deepEqual(close.InFeatureUnlockNotice.expected, ["^.+现已开放[。.]?$"]);
    const ready = close.__ScenePrivateNoticeReady;
    assert.equal(ready.recognition, "And");
    assert.deepEqual(ready.all_of, ["InFeatureUnlockNotice", "InDialogCloseReady"]);
    assert.equal(ready.box_index, 1);
    assert.equal(ready.action, undefined);
    assert.equal(close.SceneCloseClickNotice.recognition, "Custom");
    assert.equal(close.SceneCloseClickNotice.custom_recognition, "SceneNoticeStable");
    assert.equal(close.SceneCloseClickNotice.custom_recognition_param, undefined);
    assert.equal(close.SceneCloseClickNotice.next, undefined);
    assert.equal(close.SceneCloseSanctuaryHeart, undefined);
    assert.ok(!push.EpisodeSettlement.next.includes("[JumpBack]SceneCloseSanctuaryHeart"));
    for (const name of [
        "SceneCloseStoryReward",
        "SceneCloseTouchFriendship",
    ]) {
        const touch = name === "SceneCloseTouchFriendship";
        checkRepeat(close[name], name, name, name, 0, ["EpisodeAdvanced"]);
        assert.equal(close[name + "Source"].box_index, 2);
        assert.deepEqual(close[name + "Source"].all_of.slice(-1), [touch ? "InTouchCloseReady" : "InDialogCloseReady"]);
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

test("主线嵌套回跳优先交还日切，已判败仍失败，回到列表先核战果再重新寻关", () => {
    const rule = modules.EpisodePush;
    const files = rule.files.map((name) => ({
        name,
        source: readFileSync(new URL("../../assets/resource/pipeline/EpisodePush/" + name, import.meta.url), "utf8"),
    }));
    const all = Object.assign({}, ...files.map((f) => JSON.parse(f.source)));
    assert.ok(expandModule(files, rule).every((f) => !f.changed.length));
    assert.deepEqual(rule.stages.prepare.nodes, ["__EpisodeWaitSupport", "__EpisodeWaitTeam"]);
    assert.equal(rule.stages.prepare.date, "__EpisodeDateSubmitted");
    for (const [name, wait] of Object.entries({
        EpisodeReadStory: "__EpisodeWaitStory", EpisodePrepare: "__EpisodeWaitSupport",
        EpisodeContinueSupport: "__EpisodeWaitTeam", __EpisodeReconcile: "__EpisodeWaitReconcile",
        EpisodeVictoryConfirmed: "__EpisodeWaitVictory", EpisodeDismissVictory: "__EpisodeWaitVictoryExit",
    })) {
        if (name === "EpisodeReadStory" || rule.stages.prepare.nodes.includes(wait))
            assert.equal(all[name].anchor?.EpisodeUnverified, undefined, name);
        assert.deepEqual(all[name].next, [wait]);
        assert.equal(all[name].on_error, undefined);
        assert.equal(all[wait].action, undefined);
        assert.equal(all[wait].next[2], "__EpisodeDateSubmitted", wait);
        assert.ok(all[wait].next.includes("__EpisodeTitle"));
        assert.deepEqual(all[wait].on_error, ["__EpisodeTimeout", "FailedNode"]);
    }
    assert.deepEqual(all.__EpisodeDateSubmitted.next, ["__EpisodeReconcile"]);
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
        all.__EpisodeVictoryCandidateSource,
        all.EpisodeVictoryConfirmed,
    ])
        assert.deepEqual(n.all_of, ["EpisodeClear"]);
    for (const name of ["EpisodeHomeAfterDefeat", "__EpisodeDateDefeat", "__EpisodeDefeatTitle"]) {
        assert.equal(all[name].next, undefined, name);
    }
    assert.deepEqual(all.__EpisodeWaitReconcile.next.slice(-2), ["EpisodeAdvanced", "__EpisodeResumeSeek"]);
    assert.equal(all.EpisodeStoryAlreadyChecked, undefined);
    assert.deepEqual(all.__EpisodeWaitStory.next.slice(3), [
        "[JumpBack]SceneSkipTutorial", "EpisodeStoryObserved", "[JumpBack]SceneHandleCommonPopup",
        "[JumpBack]SceneCloseBuffEffects", "[JumpBack]SceneCloseStoryReward", "[JumpBack]SceneCloseClickNotice", "__EpisodeTitle",
    ]);
    checkRoundSource(all.__EpisodeResumeSeek, "EpisodeProgressRow");
    checkRoundSource(all.EpisodeStoryObserved, {
        recognition: "Or", any_of: [
            "EpisodeWaitDialogue", "InAccountRankUp", "InRewardPopup", "EpisodeStorySkip", "EpisodeStoryPrompt",
            "EpisodeVideoHint", "EpisodeVideoDownload", "InStoryRewardTitle", "InFeatureUnlockNotice",
            "InBondUnlock", {recognition: "Custom", custom_recognition: "EpisodeStoryMotion"},
        ],
    });
    assert.equal(all.__EpisodeResumeSeek.custom_action, "EpisodeResetView");
    assert.equal(all.EpisodeAdvanced.anchor?.EpisodeUnverified, undefined);
    assert.deepEqual(all.__EpisodeResumeSeek.next, ["EpisodeSeek"]);
    const altered = structuredClone(rule);
    delete altered.stages.defeat.date;
    assert.throws(() => expandModule(files, altered), /日切出口未登记/);
});

test("主线同阶段最多长按三次，战斗复现重置长按、跳过和确认，胜利重置剧情，确认推进才重置结算和战前次数", () => {
    const flow = {...resource("EpisodePush/Push"), ...resource("EpisodePush/Battle"), ...resource("EpisodePush/Settlement")};
    const dialogue = ["EpisodeSkipStory", "EpisodeConfirmStory"];
    const story = ["EpisodeVideoHold", ...dialogue];
    const stage = [...story, "EpisodeConfirmJoin", "EpisodeConfirmMvp", "EpisodeCancelSupporter"];
    for (const name of stage) assert.equal(flow[name].max_hit, dialogue.includes(name) ? 5 : ["EpisodeVideoHold", "EpisodeConfirmMvp"].includes(name) ? 3 : 1, name);
    const hold = flow.EpisodeVideoHold;
    assert.equal(hold.custom_action_param.action, "LongPress");
    assert.deepEqual(hold.custom_action_param.input_after, ["EpisodeAdvanced", "EpisodeVictoryConfirmed", "__EpisodeCombatReturn"]);
    assert.equal(hold.repeat ?? 1, 1);
    assert.equal(hold.custom_action_param.action_param.duration, 3500);
    assert.deepEqual(hold.custom_action_param.action_param.target, [640, 360]);
    const textBox = roi => ({recognition: "Custom", custom_recognition: "EpisodeButtonText", roi});
    for (const [step, risk, box] of [
        ["CancelSupporter", "normal", 0], ["ReturnHome", "normal", 0], ["ContinueSupport", "selection", 1],
        ["ConfirmJoin", "irreversible", 1], ["ConfirmMvp", "irreversible", 2], ["ConfirmStory", "irreversible", 0],
        ["SkipStory", "irreversible", 1], ["DismissVictory", "irreversible", 0], ["VideoHold", "irreversible", 0],
    ]) {
        const name = "Episode" + step;
        const source = "__" + name + "Source";
        checkRoundSource(flow[name], source);
        assert.equal(flow[source].recognition, "And", source);
        assert.equal(flow[source].box_index ?? 0, box, source);
        if (!["SkipStory", "VideoHold", "DismissVictory"].includes(step)) {
            const progress = ["EpisodeAdvanced"];
            if (step === "ConfirmMvp") progress.push("__EpisodeSupporterGone");
            if (step === "ConfirmStory") progress.push("EpisodeVictoryConfirmed", "__EpisodeCombatReturn");
            checkRepeat(flow[name], name, name, name, 0, progress, undefined, "EpisodeSeek");
        }
    }
    for (const [step, roi] of [["ConfirmJoin", "EpisodeHeroJoin"], ["ConfirmMvp", "InBattleMvpBackdrop"],
        ["ContinueSupport", "EpisodeSupport"], ["SkipStory", "__EpisodeSkipStoryVisible"]]) {
        const source = flow["__Episode" + step + "Source"];
        assert.equal(source.all_of[0], roi);
        assert.deepEqual(source.all_of.at(-1), textBox(roi));
    }
    checkRoundSource(flow.__EpisodeCombatReturn, "EpisodeCombatVisible");
    checkInverse(flow.EpisodeSkipGone, "__EpisodeSkipStoryVisible");
    assert.deepEqual(flow.__EpisodeSkipStoryVisible.all_of, [
        "EpisodeStorySkip", business("EpisodeSkipInput"),
    ]);
    checkRoundSource(flow.EpisodeGoldCandidate, "EpisodeGoldVisible");
    assert.deepEqual(flow.EpisodeGoldCandidate.next, ["SceneLoginRequired", "EpisodeDefeatStop", "EpisodeDismissGold", "EpisodeWaitBattleResult"]);
    assert.deepEqual(flow.EpisodeDismissGold.custom_action_param.action_param.target, [640, 446]);
    assert.deepEqual(flow.EpisodeDismissGold.next, ["__EpisodeWaitGoldReceipt"]);
    assert.deepEqual(flow.EpisodeDismissVictory.custom_action_param.action_param.target, [640, 446]);
    assert.deepEqual(flow.__EpisodeDismissVictorySource.all_of, [
        {recognition: "Custom", custom_recognition: "EpisodeClearArea"}, business("EpisodeVictoryInput"),
    ]);
    assert.deepEqual(flow.__EpisodeConfirmStorySource.all_of, [
        "EpisodeStoryConfirm", business("EpisodeStoryInput"),
    ]);
    assert.deepEqual(flow.__EpisodeMvpPending.any_of, ["InBattleLoot", "InBattleMvpConfirm"]);
    assert.deepEqual(flow.__EpisodeMvpGone.any_of, ["__EpisodeMvpPending"]);
    assert.equal(flow.__EpisodeMvpGone.inverse, true);
    assert.deepEqual(flow.EpisodeConfirmMvp.custom_action_param.input_after, ["EpisodeAdvanced", "__EpisodeSupporterGone"]);
    for (const [name, node] of Object.entries(flow)) {
        if (!node.next?.includes("[JumpBack]SceneHandleCommonPopup")) continue;
        for (const popup of modules.EpisodePush.popup) {
            assert.equal(node.next.filter(n => n === "[JumpBack]" + popup).length, 1, `${name} ${popup}`);
        }
    }
    const buff = flow.EpisodeSettlement.next.indexOf("[JumpBack]SceneCloseBuffEffects");
    assert.ok(buff >= 0 && buff < flow.EpisodeSettlement.next.indexOf("[JumpBack]EpisodeConfirmMvp"));
    assert.deepEqual(flow.__EpisodeConfirmMvpSource.all_of, [
        "InBattleMvpBackdrop", business("EpisodeMvpInput"), textBox("InBattleMvpBackdrop"),
    ]);
    const branches = ["EpisodeVideoHint", "EpisodeVideoDownload"].map(roi => ({
        recognition: "And", all_of: [roi, textBox(roi)], box_index: 1,
    }));
    assert.deepEqual(flow.__EpisodeVideoHoldVisual, {
        recognition: "Or", any_of: [...branches, business("EpisodeVideoMotion")],
    });
    assert.deepEqual(flow.__EpisodeVideoHoldSource.all_of, [
        "__EpisodeVideoHoldVisual", business("EpisodeVideoInput"),
    ]);
    assert.deepEqual(flow.__EpisodeVideoBlocked.any_of, [
        "EpisodeStoryPrompt", "EpisodeStoryConfirm", "EpisodeSettlementVisible", "InSkippableTutorial", "EpisodeWaitDialogue", "EpisodeCombatVisible",
    ]);
    assert.equal(flow.__EpisodeVideoObserved.action, undefined);
    assert.equal(flow.__EpisodeVideoObserved.recognition, "And");
    assert.deepEqual(flow.__EpisodeVideoObserved.all_of, [
        {recognition: "Or", any_of: [
            {recognition: "And", all_of: [
                {recognition: "Or", any_of: ["EpisodeVideoHint", "EpisodeVideoDownload"]},
            ]},
            {recognition: "Custom", custom_recognition: "EpisodeStoryMotion"},
        ]},
    ]);
    const battle = resource("EpisodePush/BattleRecognition");
    assert.ok(battle.EpisodeMotionExcluded.any_of.includes("EpisodeSettlementVisible"));
    assert.deepEqual(battle.__EpisodeBattleOrResult.any_of, ["EpisodeCombatVisible", "EpisodeClear", "EpisodeFailed"]);
    assert.deepEqual(battle.EpisodeSkipBlocked.any_of, [
        "EpisodeStoryPrompt", "EpisodeStoryConfirm", "InSkippableTutorial", "EpisodeVideoHint", "EpisodeVideoDownload",
        "InBattleTeamWarning", "EpisodePowerWarning", "EpisodeSettlementVisible", "__EpisodeBattleOrResult",
    ]);
    assert.ok(flow.EpisodeSettlementVisible.any_of.includes("InFeatureUnlockNotice"));
    for (const name of ["EpisodeStoryReturn", "EpisodeWaitBattleResult", "EpisodeSettlement"]) {
        assert.equal(flow[name].next.at(-1), "[JumpBack]EpisodeVideoHold", name);
        assert.ok(!flow[name].next.includes("[JumpBack]EpisodeMotionHold"), name);
    }
    assert.equal(flow.EpisodeMotionHold?.action, undefined);
    assert.deepEqual(flow.EpisodeVictoryConfirmed.all_of, ["EpisodeClear"]);
    // GuardCapture needs the actual candidate name in each outer list.
    assert.equal(flow.EpisodeAdvanced.recognition, "Custom");
    assert.equal(flow.EpisodeAdvanced.custom_recognition, "EpisodeProgress");
    assert.deepEqual(flow.EpisodeStoryReturn.next.slice(-3), [
        "[JumpBack]EpisodeWaitDialogue", "EpisodeAdvanced", "[JumpBack]EpisodeVideoHold",
    ]);
    assert.equal(flow.EpisodeProgressRow.recognition, "And");
    assert.deepEqual(flow.EpisodeProgressRow.all_of, [
        "InEpisode", business("EpisodeMissionList"),
    ]);
    assert.deepEqual(flow.EpisodeSettlement.next.slice(-5), [
        "EpisodeReturnFromHome", "[JumpBack]EpisodeWaitDialogue", "EpisodeAdvanced",
        "[Anchor]EpisodeDialogueReturn", "[JumpBack]EpisodeVideoHold",
    ]);
    assert.deepEqual(flow.EpisodeReturnFromHome.any_of, ["InLoginSignIn", "InHomeArrived"]);
    assert.deepEqual(flow.EpisodeReturnFromHome.custom_action_param.sub, ["SceneAnyEnterHome", "SceneEnterEpisode"]);
    assert.deepEqual(flow.EpisodeReturnFromHome.next, ["EpisodeSettlement"]);
    const advanced = [...stage, ...Object.keys(battleButtons), "__EpisodeAwaitReceipt"];
    const resets = {
        __EpisodeSupporterGone: ["EpisodeConfirmMvp"],
        __EpisodeCombatReturn: story,
        EpisodeVictoryConfirmed: story, EpisodeAdvanced: advanced, __EpisodeResetStage: [...stage, "__EpisodeAwaitReceipt"],
    };
    for (const [name, nodes] of Object.entries(resets)) {
        assert.equal(flow[name].custom_action, "ClearHitCount", name);
        assert.deepEqual(flow[name].custom_action_param, {nodes, strict: true}, name);
    }
    for (const [name, node] of Object.entries(flow)) {
        if (node.custom_action === "ClearHitCount" && node.custom_action_param.nodes.some((key) => advanced.includes(key))) {
            assert.ok(Object.hasOwn(resets, name), name);
        }
    }
});

test("标题最多三击，原页未消失时失败，确认到厅才清零", () => {
    const login = resource("SceneManager/SceneLogin");
    const scene = resource("Interface/Scene");
    const nav = resource("SceneManager/SceneNavigation");
    const key = "__ScenePrivateLoginContinue";
    const title = login[key];
    const exhausted = key + "Exhausted";
    assert.deepEqual(login[key + "Source"].all_of, ["EnterGame", "InBusinessInputClear"]);
    assert.equal(title.action, "Custom");
    assert.equal(title.custom_action, "BusinessRelogin");
    assert.equal(title.repeat ?? 1, 1);
    assert.equal(title.max_hit, 3);
    assert.equal(title.on_error, undefined);
    assert.deepEqual(title.next.slice(-3), [key + "Gone", key, exhausted]);
    assert.deepEqual(login[key + "GoneSource"].all_of, ["EnterGame"]);
    checkRoundSource(login[exhausted], exhausted + "Source");
    assert.deepEqual(login[exhausted + "Source"].all_of, login[key + "Source"].all_of);
    assert.equal(login[exhausted].action, "Custom");
    assert.equal(login[exhausted].custom_action, "FalseAction");
    assert.equal(login[exhausted].on_error, undefined);
    assert.equal(login[exhausted].next, undefined);
    for (const parent of [
        login.__ScenePrivateLoginObserve, scene.SceneAnyEnterHome, scene.SceneWaitDateHome,

    ]) {
        const candidate = parent === login.__ScenePrivateLoginObserve ? key : "[JumpBack]" + key;
        const index = parent.next.indexOf(candidate);
        assert.ok(index >= 0);
        assert.equal(parent.next[index + 1], exhausted);
    }
    for (const target of ["Mailbox", "SecretShop", "Summon"]) {
        const wait = nav["__ScenePrivate" + target + "Wait"];
        const title = "__ScenePrivateDateTo" + target + "Relogin";
        const network = "__ScenePrivateNetworkTo" + target;
        assert.ok(wait.next.includes(title) && wait.next.includes(network));
        assert.equal(nav[title].custom_action, "BusinessRelogin");
        assert.deepEqual(nav[network].custom_action_param.sub, ["__ScenePrivateLoginObserve"]);
        for (const node of [title, network]) assert.deepEqual(nav[node].next, ["SceneEnter" + target]);
    }
    const success = resource("SceneManager/SceneHome")[homeSuccess];
    checkRoundSource(success, homeSuccess + "Source");
    assert.deepEqual(resource("SceneManager/SceneHome")[homeSuccess + "Source"].all_of, ["InHomeArrived"]);
    assert.equal(success.custom_action, "ClearHitCount");
    assert.deepEqual(success.custom_action_param, {nodes: [key], strict: true});
});

test("双端回厅共用有效箭头，页名只辅助判断换层", () => {
    const common = resource("SceneManager/SceneCommon");
    const key = "__ScenePrivateAnyExit";
    const last = "[JumpBack]__ScenePrivateHomeBack";
    assert.deepEqual(resource("Interface/Scene").SceneAnyEnterHome.next.slice(-2), ["[JumpBack]" + key, last]);
    assert.equal(resource("SceneManager/SceneLogin").__ScenePrivateLoginObserve.next.at(-1), last);
    assert.deepEqual(common[key + "Source"].all_of, [
        "__ScenePrivateBackButton",
        {recognition: "Or", any_of: ["__ScenePrivateExitPage", {recognition: "DirectHit"}]},
    ]);
    assert.deepEqual(common.__ScenePrivateBackButton.all_of, ["__ScenePrivateArrow", "__ScenePrivateArrowLit"]);
    assert.equal(common[key].post_delay, 1000);
    assert.equal(common[key].max_hit, 100);
    checkSceneInput(common[key], "back", [homeSuccess]);
    checkSceneInput(common.__ScenePrivateGrowthExit, "click", ["__ScenePrivateForestReached", homeSuccess]);
    checkSceneInput(common.__ScenePrivateForestExit, "click", ["__ScenePrivateSanctuaryReached", homeSuccess]);
    checkSceneInput(common.__ScenePrivateMailboxExit, "click", [homeSuccess]);
    checkSceneInput(common.__ScenePrivateBuffEffectsClose, "center", [homeSuccess]);
    checkSceneInput(common.__ScenePrivateFriendshipArrivalClose, "center", [homeSuccess]);
    checkSceneInput(resource("SceneManager/SceneArena").__ScenePrivateArenaReturnToList, "click", ["__ScenePrivateArenaListReached"]);
    const net = resource("SceneManager/SceneNetwork");
    checkSceneInput(net.__ScenePrivateDisconnectClose, "click", []);
    checkSceneInput(net.__ScenePrivateRetry, "click", []);
    checkInverse(common.__ScenePrivateNetworkClearReached, "__ScenePrivateNetworkBlocked");
    assert.deepEqual(net.__ScenePrivateNetworkBlocked.any_of, ["__ScenePrivateNetworkVisible", "SceneWaitBlackScreenLoadingExitSource"]);
    assert.equal(common.__ScenePrivateNetworkClearReached.custom_action, "NetworkRecovered");
    const baseNetwork = {...resource("Interface/SceneNetwork"), ...resource("Interface/SceneArena")};
    const pending = net.__ScenePrivateNetworkPending;
    assert.deepEqual(pending.all_of, ["__ScenePrivateNetworkVisible"]);
    assert.deepEqual(net.__ScenePrivateNetworkWait.next, ["__ScenePrivateNetworkReady", "__ScenePrivatePromptGone", "[JumpBack]__ScenePrivateNetworkPending"]);
    for (const entry of ["SceneWaitNetworkExit", "SceneArenaWaitNetworkExit"]) {
        const list = baseNetwork[entry].next;
        assert.equal(list[1], "[JumpBack]__ScenePrivateNetworkDiamondPending");
        assert.deepEqual(net.__ScenePrivateNetworkDiamondPending.all_of, ["InNetworkDiamond"]);
        assert.equal(net.__ScenePrivateNetworkDiamondPending.next, undefined);
        assert.ok(list.indexOf("__ScenePrivateRetry") >= 2);
        assert.equal(list.at(-1), "[JumpBack]__ScenePrivateNetworkPending");
    }
    assert.equal(pending.action, "DoNothing");
    assert.equal(pending.post_delay, 1000);
    assert.equal(pending.next, undefined);
    for (const name of ["DiamondGone", "PromptGone", "RetryGone", "DisconnectGone"]) {
        assert.deepEqual(net["__ScenePrivate" + name].next, ["__ScenePrivateNetworkClearReached", "__ScenePrivateNetworkVisible"]);
    }
    for (const name of ["RegularRetry", "VersionRetry", "DisconnectCloseSource"]) {
        assert.ok(net["__ScenePrivate" + name].all_of.at(-1).endsWith("Clear"));
    }
    assert.deepEqual(net.__ScenePrivateRetrySource.any_of, ["__ScenePrivateRegularRetry", "__ScenePrivateVersionRetry"]);
    const pages = resource("Interface/InScene/Guild");
    const boss = readPipeline("WorldBoss");
    const recognition = resource("WorldBoss/Recognition");
    for (const page of [pages.InGuild, pages.InWorldBoss]) {
        assert.equal(page.all_of[0], "__ScenePrivateBackButton");
    }
    for (const [step, source] of [["First", "__WorldBossAssist"], ["Last", "__WorldBossAssist"], ["ConfigureSource", "__WorldBossFormation"]]) {
        const checks = boss["__WorldBoss" + step].all_of;
        assert.deepEqual(step === "ConfigureSource" ? checks.slice(0, -1) : checks, [source]);
        assert.deepEqual(recognition[source].all_of.slice(-1), ["InWorldBossTitle"]);
    }
    for (const step of ["Skip", "Open", "Loot", "Settle"]) {
        const next = boss["__WorldBoss" + step].next;
        assert.ok((next.length === 1 ? boss[next[0]].next : next).includes("[JumpBack]SceneWaitNetworkExit"));
    }
    const rewards = resource("Interface/SceneRewards");
    checkSceneInput(rewards.SceneCloseAccountRankUp, "click", ["EpisodeAdvanced", homeSuccess]);
    checkSceneInput(rewards.SceneCloseRewardPopup, "center", ["EpisodeAdvanced", homeSuccess], "InRewardPopup");
});

test("关闭前共用整项额度，首次观察不因回跳重置，弹窗未消失不放行", () => {
    const open = resource("OpenGame"),
        home = resource("SceneManager/SceneHome"),
        popup = resource("Interface/SceneRewards");
    const arena = readPipeline("Arena");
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
    for (const node of [
        home.__ScenePrivateHomeWakeRestart,
        open.StuckRepairAction.action.param,
    ])
        assert.equal(node.custom_action_param.sub[0], "SceneCloseForRestart");
    assert.deepEqual(arena.__ArenaRecover.custom_action_param.sub, ["SceneRecoverUnknown"]);
    const recovery = resource("Interface/SceneRecovery");
    assert.deepEqual(recovery.SceneRecoverUnknown.next, ["SceneObserveUnknown"]);
    assert.deepEqual(recovery.SceneObserveUnknown.next, ["[Anchor]SceneRecoveryDecision", "FailedNode"]);
    assert.deepEqual(recovery.SceneBusinessRestart.custom_action_param.sub, ["SceneCloseForRestart", "OpenGame", "SceneWaitDateHome"]);
    assert.equal(recovery.SceneObserveUnknown.custom_action, "ObserveUnknown");
    const shopTask = JSON.parse(readFileSync(new URL("../../assets/tasks/SecretShop.json", import.meta.url), "utf8")).task[0];
    assert.equal(shopTask.pipeline_override.SceneBusinessRestart.max_hit, 1);
    assert.deepEqual(readPipeline("SecretShop").__SecretShopFresh.custom_action_param.nodes, ["SceneBusinessRestart"]);
    for (const node of [
        home.__ScenePrivateHomeTryWake,
        home.__ScenePrivateHomeWakeWait,
    ]) {
        assert.equal(node.timeout, 7000);
        assert.ok(node.next.every((k) => !k.startsWith("[JumpBack]")));
        assert.ok(node.next.includes("InCommonPopup") && node.next.includes("InSceneOverlay"));
    }
    assert.equal(home.__ScenePrivateHomeTryWake.on_error, undefined);
    assert.deepEqual(home.__ScenePrivateHomeTryWake.target, [640, 360, 1, 1]);
    assert.equal(open.OpenGamePatchDownload.pre_delay, 0);
    assert.equal(open.OpenGamePatchDownloadSource.pre_delay, 200);
    assert.deepEqual(open.OpenGamePatchDownloadSource.all_of, ["InPatchDownload", "OpenGamePatchProceed"]);
    checkRoundSource(popup.SceneHandleCommonPopup, "SceneHandleCommonPopupSource");
    assert.deepEqual(popup.SceneHandleCommonPopupSource.any_of, ["InCommonPopup"]);
    assert.equal(popup.SceneHandleCommonPopup.next.at(-1), "__ScenePrivateBusinessInputClearReached");
    checkInverse(resource("SceneManager/SceneCommon").__ScenePrivateBusinessInputClearReached, "InBusinessInputBlocked");
    assert.deepEqual(popup.__ScenePrivateRankArrow.roi, [619, 678, 36, 28]);
    assert.equal(popup.__ScenePrivateRankArrow.template, "SceneManager/RankArrow.png");
    assert.equal(popup.__ScenePrivateRankArrow.threshold, 0.9);
    const stopTap = resource("DailyFreeSummon/Recognition").__SummonStopTap.any_of;
    assert.ok(stopTap.includes("SceneWaitBlackScreenLoadingExitSource"));
    assert.ok(!stopTap.includes("SceneWaitBlackScreenLoadingExit"));
    assert.deepEqual(popup.SceneCloseAccountRankUpSource.all_of, ["InAccountRankUp", "__ScenePrivateRankArrow"]);
    assert.equal(popup.SceneCloseAccountRankUpSource.box_index, 1);
    const guards = resource("Interface/InScene/Rewards");
    assert.equal(guards.InBusinessInputBlocked.recognition, "Or");
    assert.ok(guards.InBusinessInputBlocked.any_of.includes("InCommonPopup"));
});

test("主线先预览再定位，章节输入保留原滑动和点击，战斗设置必须净空", () => {
    const push = resource("EpisodePush/Push");
    assert.deepEqual(push.EpisodeSeek.next.slice(-5), [
        "EpisodePreview", "EpisodeReadStory", "EpisodePrepare", "EpisodeUp", "EpisodeDown",
    ]);
    assert.equal(push.EpisodePreview.action, undefined);
    assert.deepEqual(push.EpisodePreview.all_of, ["EpisodeAvailable"]);
    const recognition = resource("EpisodePush/Recognition");
    assert.equal(recognition.EpisodeRowTitle, undefined);
    assert.equal(recognition.EpisodeMission, undefined);
    assert.deepEqual(recognition.EpisodeStageFocus.all_of[0].roi, [34, 214, 40, 37]);
    for (const [step, row, status] of [
        ["Up", "EpisodeStageCheck", "EpisodeChecked"],
        ["Down", "EpisodeStageLock", "EpisodeLocked"],
        ["ReadStory", "EpisodeStoryStage", "EpisodeAvailable"],
        ["Prepare", "EpisodeFightStage", "EpisodeAvailable"],
    ]) {
        const name = "Episode" + step;
        const node = push[name];
        const swipe = step === "Up" || step === "Down";
        const conditions = [row, status];
        if (!swipe) conditions.push({recognition: "Custom", custom_recognition: "EpisodeButtonText", roi: row});
        assert.deepEqual(push["__" + name + "Source"], {
            recognition: "And", all_of: conditions, box_index: swipe ? 0 : 2,
        });
        assert.equal(node.recognition, "Custom");
        assert.equal(node.repeat ?? 1, 1);
        if (swipe) {
            assert.equal(node.custom_recognition, "EpisodeSeek" + step);
            assert.equal(node.action, "Swipe");
            assert.deepEqual(node.begin, [54, step === "Up" ? 332 : 232]);
            assert.deepEqual(node.end, [54, step === "Up" ? 232 : 332]);
            assert.equal(node.duration, 320);
            assert.deepEqual(node.post_wait_freezes, {rate_limit: 220, time: 220, target: [20, 190, 350, 115]});
            assert.deepEqual(node.next, ["EpisodeSeek"]);
        } else {
            assert.equal(node.enabled, false);
            assert.equal(node.custom_recognition, "EpisodeRemember");
            const retry = "__EpisodeRetry" + step;
            checkRepeat(node, name, retry, retry, 0, ["EpisodeAdvanced"], undefined, "EpisodeSeek");
        }
    }
    const settings = resource("EpisodePush/Settings");
    for (const key of ["Speed", "Auto"]) {
        const node = settings["EpisodeSet" + key];
        assert.equal(node.recognition, "Custom");
        assert.equal(node.custom_recognition, "Episode" + key + "Switch");
        const retry = "__EpisodeRetry" + key;
        checkRepeat(node, "EpisodeSet" + key, retry, retry, 0, key === "Speed" ? [] : ["EpisodeAdvanced"], undefined, key === "Speed" ? undefined : "EpisodeSeek");
        assert.equal(node.repeat ?? 1, 1);
        assert.deepEqual(node.next, ["EpisodeWaitBattleResult"]);
    }
    for (const key of ["EpisodeSpeedSingle", "EpisodeSpeedDouble", "EpisodeAutoIdle"]) {
        assert.equal(settings[key].recognition, "And");
        assert.deepEqual(settings[key].all_of.slice(-1), ["EpisodeCombatVisible"]);
    }
});

test("竞技场 NPC 页直接挑战当前可用对手，未选中时才点徽标，刷新只保存头像", () => {
    const flow = readPipeline("Arena");
    assert.equal(flow.__ArenaRefresh.custom_recognition, "ArenaRefreshTarget");
    assert.deepEqual(flow.__ArenaNpcList.next.slice(6), ["__ArenaNpcChallenge", "__ArenaNpcPick"]);
    assert.deepEqual(flow.__ArenaNpcPick.next.slice(6), ["__ArenaNpcChallenge", "__ArenaNpcPick"]);
    assert.deepEqual(flow.__ArenaNpcChallenge.next.slice(6), ["__ArenaFlagOffer", "[Anchor]ArenaPrepare", "__ArenaNpcChallenge"]);
    assert.deepEqual(flow.__ArenaNpcPickSource.all_of, [
        {recognition: "TemplateMatch", roi: [297, 164, 70, 355], template: "Arena/NpcBadge.png", threshold: 0.84, order_by: "Vertical"},
        "InArenaNpc",
    ]);
    const challenge = flow.__ArenaNpcChallengeSource.all_of;
    assert.equal(challenge[0].recognition, "Or");
    assert.equal(challenge[0].any_of.length, 2);
    assert.equal(challenge[0].any_of[0], "__ArenaChallenge");
    const retry = challenge[0].any_of[1];
    assert.equal(retry.recognition, "And");
    assert.equal(retry.all_of[0].template, "Arena/RetryNpc.png");
    assert.equal(retry.all_of[1].recognition, "ColorMatch");
    assert.equal(retry.all_of.length, 2);
    assert.deepEqual(challenge.slice(1), ["InArenaNpc"]);
});

test("竞技场选行复核可用行和未选状态，挑战、NPC 选敌与刷新开窗跨网络恢复共用次数", () => {
    const flow = readPipeline("Arena");
    const stop = ["SceneArenaWaitNetworkExit", "__ArenaInterrupted", "InCommonPopup", "InDateChange", "InLogin"];
    const picks = {
        NpcPick: ["__ArenaNpcChallengeSource"],
        NpcChallenge: ["__ArenaNpcPrepareSource", "__ArenaFlagDialog"],

    };
    for (const rank of ["First", "Second", "Third"]) {
        const name = "__Arena" + rank;
        checkRepeat(flow[name], name, ["__ArenaSelectionVisible", ...stop], "__ArenaRetry" + rank, 0, ["__ArenaCheckFirst", "__ArenaCheckSecond", "__ArenaCheckThird"], undefined, "__ArenaPvpList");
        assert.equal(flow[name].on_error, undefined, name);
        const check = "__ArenaCheck" + rank;
        checkRepeat(flow[check], check, ["InArenaTeamReady", "__ArenaFlagDialog", ...stop], check, 0,
            ["__ArenaWon", "__ArenaLost"], undefined, "__ArenaPvpList");
        assert.equal(flow[check].on_error, undefined);
    }
    for (const [key, waits] of Object.entries(picks)) {
        const name = "__Arena" + key;
        const progress = key === "NpcPick" ? ["__ArenaNpcChallenge"] : ["__ArenaWon", "__ArenaQuickWon", "__ArenaLost"];
        checkRepeat(flow[name], name, [...waits, ...stop], name, 0, progress, undefined, "__ArenaNpcList");
        assert.equal(flow[name].on_error, undefined);
    }
    assert.equal(flow.__ArenaRefreshWatch.custom_action, "ArenaRefreshWatch");
    checkRepeat(flow.__ArenaRefresh, "__ArenaRefresh", ["InCommonPopup", "InDateChange", "InLogin", "EmptyNode"], "__ArenaRefreshSource",
        0, ["__ArenaChanged"], undefined, "__ArenaPvpList");
    assert.equal(flow.__ArenaRefresh.on_error, undefined);
    for (const [key, wait] of Object.entries({
        DisableQuick: "__ArenaQuickStillOn", EnableAuto: "__ArenaAutoOff",
        QuickWon: "__ArenaQuickWinVisible", Won: "__ArenaWinVisible", Lost: "__ArenaLossVisible",
        CancelRefresh: "__ArenaRefreshDialogVisible", CancelFlags: "__ArenaFlagDialogVisible",
        SelectSky: ["__ArenaSkyReadySource", ...stop], BackFromTeam: ["InArenaList", ...stop],
    })) {
        const name = "__Arena" + key;
        const after = ["QuickWon", "Won", "Lost"].includes(key) ? ["__ArenaNpcPrepare", "__ArenaPvpPrepare"] :
            ["CancelRefresh", "CancelFlags", "BackFromTeam"].includes(key) ? [] : ["__ArenaWon", "__ArenaQuickWon", "__ArenaLost"];
        checkRepeat(flow[name], name, wait, key === "SelectSky" ? "__ArenaRetrySelectSky" : name, 0, after);
        assert.ok(flow[name].next.includes("__ArenaInterrupted"), name);
    }
    assert.deepEqual(flow.__ArenaSelectSkySource.all_of, [
        "__ArenaFriendOffer", "__ArenaSkyOffer", "__ArenaFlagDialog",
    ]);
    const retry = flow.__ArenaRetrySelectSky;
    assert.equal(retry.recognition, "And");
    assert.deepEqual(retry.all_of, ["__ArenaSelectSkySource"]);
    assert.equal(retry.box_index, 0);
    for (const key of ["action", "next", "on_error", "anchor"]) assert.equal(retry[key], undefined, key);
});

test("导航的等待结果与补点源分开，复认原入口并保留各页面停止条件", () => {
    const network = "__ScenePrivateNetworkVisible";
    const stop = [network, "InDateChange", "InLogin", "InCommonPopup"];
    const popup = [network, "InCommonPopup", "InLogin", "InDateChange"];
    const arena = ["InArenaDisconnected", ...popup];
    const guild = ["__ScenePrivateGuildBlockedSource", ...popup];
    const daily = ["InNetworkDiamond", "InNetworkPrompt", "InDateChange", "InLogin", "InCommonPopup"];
    const scenes = Object.assign({}, ...["SceneArena", "SceneForge", "SceneGuild", "SceneNavigation", "SceneSanctuary"]
        .map((name) => resource("SceneManager/" + name)));
    for (const [suffix, waits, after = [waits[0]], peer] of [
        ["ArenaOpen", ["InArenaHub", ...arena], ["__ScenePrivateEnterNormal", "InArenaList"]],
        ["EnterNormal", ["InArenaList", "__ScenePrivateArenaWeeklyTitle", "__ScenePrivateArenaRankCloseSource", "__ScenePrivateArenaHallCloseSource", ...arena]],
        ["ArenaWeeklySelect", ["__ScenePrivateArenaWeeklyClaimSource", ...arena], ["__ScenePrivateArenaWeeklyClaim"]],
        ["ArenaWeeklyClaim", ["InArenaList", "__ScenePrivateArenaRankCloseSource", "__ScenePrivateArenaHallCloseSource", ...arena]],
        ["ArenaSelectNpc", ["InArenaNpc", ...arena]],
        ["ArenaSelectPvp", ["InArenaPvp", ...arena]],
        ["OpenForge", ["InForge", network, "InDateChange", "InLogin", "InForgeCommonPopup"]],
        ["OpenMailbox", ["InMailbox", ...stop], ["InMailbox"], "__ScenePrivateShopOpenMailbox"],
        ["ShopOpenMailbox", ["InMailbox", ...stop], ["InMailbox"], "__ScenePrivateOpenMailbox"],
        ["OpenSecretShop", ["InSecretShop", ...stop]],
        ["OpenSummon", ["InSummon", ...stop]],
        ["OpenEpisode", ["InEpisode", "EpisodeDialogueReached", "InSkippableTutorial", "__ScenePrivateTitle", ...popup], ["InEpisode", "EpisodeDialogueReached"]],
        ["OpenSanctuary", ["InSanctuary", ...stop]],
        ["OpenForest", ["InForest", ...stop]],
        ["GuildMenu", ["__ScenePrivateGuildMenuReady", "__ScenePrivateGuildBlockedSource", network, "InLogin"],
            ["__ScenePrivateOpenGuild", "InGuild"]],
        ["OpenGuild", ["__ScenePrivateGuildTitle", "InDialogCloseReady", ...guild], ["InGuild"]],
        ["OpenWorldBoss", ["InWorldBossTitle", ...guild], ["InWorldBoss", "__ScenePrivateWorldBossReached"]],
    ]) {
        const name = "__ScenePrivate" + suffix;
        const receipts = after.map(page => /^In(ArenaList|Mailbox|SecretShop|Forge|Guild|Episode|Sanctuary|Forest|Summon)$/.test(page)
            ? "__ScenePrivate" + page.slice(2) + "Reached" : page);
        const resume = suffix === "OpenSecretShop" ? "__ScenePrivateDateToSecretShop" : undefined;
        checkRepeat(scenes[name], name, waits, name, 0, receipts, peer, resume);
    }
    assert.deepEqual(scenes.__ScenePrivateOpenForgeSource.all_of, ["__ScenePrivateForgeAnvil", "InHome"]);
    const arenaNext = [...scenes.__ScenePrivateArenaListWait.next];
    arenaNext.splice(arenaNext.indexOf("[JumpBack]SceneHandleCommonPopup") + 1, 0, "SceneOperationHome");
    assert.deepEqual(scenes.__ScenePrivateEnterNormal.next, arenaNext);
    const energy = readPipeline("ShopEnergy");
    for (const [key, target, direct, after] of [
        ["Open", "Shop", "__ShopEnergyToGeneral", "__ShopEnergyFindGeneral"],
        ["ToGeneral", "General", "__ShopEnergyFree", "__ShopEnergyFindFree"],
        ["ToExchange", "Exchange", "__ShopEnergyConquestCard", "__ShopEnergyFindConquest"],
    ]) {
        const name = "__ShopEnergy" + key;
        checkRepeat(energy[name], name, ["__ShopEnergy" + target, ...daily], name, 0, [direct, after], undefined, "__ShopEnergyDate");
        assert.deepEqual(energy[name].next.slice(-2), [direct, after]);
        assert.ok(resource("ShopEnergy/Search")[after].all_of.length > 0);
        const checks = resource("ShopEnergy/FlowSources")[name + "Source"].all_of;
        assert.ok(energy[name].next.includes("[JumpBack]SceneWaitNetworkExit"), name);
    }
    const choose = readPipeline("DailyFreeSummon").__SummonChoose;
    checkRepeat(choose, "__SummonChoose", ["__SummonSelected", ...daily, "__SummonWishEditor"], "__SummonChoose", 0, []);
    assert.deepEqual(resource("DailyFreeSummon/FlowSources").__SummonChooseSource.all_of, ["__SummonTab", "InSummon"]);
});

test("公共弹窗复认同一弹窗并使用关闭按钮框", () => {
    for (const [path, nodes, after] of [
        ["Interface/Scene", {SceneCloseStartupNotice: 0}, [homeSuccess]],
        ["Interface/SceneForge", {ForgeCloseLevel: 1}, [
            "__ForgeSold", "__ForgeClaimed", "__ForgeAdvanced", "__ForgeWin", "__ForgeLoss",
        ]],
        ["Interface/SceneGuild", {SceneCloseGuildSupportReceipt: 2, SceneCloseGuildSignInReceipt: 2}, []],
        ["SceneManager/SceneArena", {__ScenePrivateArenaRankClose: 1, __ScenePrivateArenaHallClose: 1}, ["__ScenePrivateArenaListReached"]],
        ["SceneManager/SceneLogin", {
            __ScenePrivateCloseEventPopup: 0, __ScenePrivatePackClose: 0, __ScenePrivateDateClose: 0,
        }, [homeSuccess]],
    ]) {
        const flow = resource(path);
        for (const [name, box] of Object.entries(nodes)) {
            checkRepeat(flow[name], name, name, name, 0, after);
            assert.equal(flow[name + "Source"].box_index ?? 0, box, name);
        }
    }
    assert.deepEqual(resource("Interface/SceneForge").ForgeCloseLevelSource.pre_wait_freezes,
        {rate_limit: 300, time: 300, target: [280, 202, 725, 340]});
    const sign = "__ScenePrivateSignInConfirm";
    const node = resource("SceneManager/SceneLogin")[sign];
    checkRepeat(node, sign, sign, sign, 0, []);
    assert.equal(node.max_hit, undefined);
});

test("只有独立启动的登录观察按确认按钮处理连续签到，公共签到仍要求活动标题", () => {
    const login = resource("SceneManager/SceneLogin");
    const observe = login.__ScenePrivateLoginObserve;
    const sign = "__ScenePrivateLoginSignInConfirm";
    assert.ok(observe.next.includes("[JumpBack][Anchor]LoginSignIn"));
    assert.equal(observe.anchor.LoginSignIn, "__ScenePrivateSignInConfirm");
    const {task} = JSON.parse(readFileSync(new URL("../../assets/tasks/AndroidOpenGame.json", import.meta.url), "utf8"));
    assert.equal(task[0].pipeline_override.__ScenePrivateLoginObserve.anchor.LoginSignIn, sign);
    assert.deepEqual(login.__ScenePrivateSignInConfirmSource.all_of, ["__ScenePrivateSignInButton", "InLoginSignIn"]);
    assert.deepEqual(login[sign + "Source"].all_of, ["__ScenePrivateSignInButton"]);
    checkRepeat(login[sign], sign, sign, sign, 0, []);
    assert.equal(login[sign].max_hit, undefined);
});

test("铁匠十五个动作分别绑定纯识别来源，未发撤回后不能沿旧图返回首页或记录进度", () => {
    const flow = readPipeline("ArtenaForge");
    const rec = resource("ArtenaForge/Recognition");
    const pipeline = {UnderLimit: "normal", LeaveGate: "normal"};
    assert.equal(flow.__ForgeClaim.enabled ?? true, true);
    const direct = ["Sell", "Claim", "Fever", "Upgrade", "StartBattle", "Win", "Loss"];
    for (const name of [...repeatRisks["ArtenaForge/Flow"].normal, ...direct.map(step => "__Forge" + step)]) {
        const node = flow[name];
        const step = name.slice("__Forge".length);
        const source = name + "Source";
        const risk = pipeline[step];
        if (risk) checkRoundSource(node, source);
        else assert.equal(node.custom_recognition, "ForgeInput", name);
        assert.equal(node.action, ["Claim", "Fever"].includes(step) ? "Click" : "Custom", name);
        assert.equal(node.repeat ?? 1, 1, name);
        assert.deepEqual(node.pre_wait_freezes, rec[source].pre_wait_freezes, name);
        assert.equal(rec[source].recognition, "And", source);
        assert.equal(rec[source].box_index ?? 0, ["UnderLimit", "Upgrade", "LeaveGate"].includes(step) ? 1 : 0, source);
        for (const field of ["action", "anchor", "next", "on_error"]) assert.equal(rec[source][field], undefined, source);
    }
    assert.deepEqual(rec.__ForgeUpgradeSource.all_of, ["ForgePanel", "ForgeUpgradeTarget"]);
    assert.deepEqual(rec.__ForgeWinSource.all_of, ["ForgeConfirm", "ForgeVictory", "ForgeExtraReward"]);
    assert.deepEqual(rec.__ForgeLossSource.all_of, ["ForgeReturn", "ForgeDefeat"]);
    assert.deepEqual(flow.__ForgeLoss.custom_action_param.action_param.target, [570, 504, 22, 22]);
    for (const [name, checks] of [["__ForgeHome", ["ForgeReady"]], ["__ForgeProgress", ["ForgeAuto", "ForgeProgress"]]]) {
        assert.equal(flow[name].recognition, "And");
        assert.deepEqual(flow[name].all_of, [...checks]);
        assert.equal(flow[name].box_index ?? 0, 0);
    }
});

test("铁匠复认使用只读入口，等待条件不充当目标，不重复写入库存、技能和挑战状态", () => {
    const flow = readPipeline("ArtenaForge");
    const rec = resource("ArtenaForge/Recognition");
    assert.deepEqual(resource("Interface/InScene/Forge").InForgeCommonPopup.any_of, ["InCommonPopup", "InForgeLevel"]);
    const stop = ["InNetworkDiamond", "InNetworkPrompt", "InDateChange", "InForgeCommonPopup", "InLogin"];
    const sale = ["__ForgeSold", "__ForgeUnderLimit"];
    for (const [key, wait, source, box, after, peer] of [
        ["OpenFull", ["ForgeBox", ...stop], "RetryOpenFull", 0, sale, "__ForgeOpenBox"],
        ["OpenBox", ["ForgeBox", ...stop], "RetryOpenBox", 0, sale, "__ForgeOpenFull"],
        ["UnderLimit", "ForgeBoxCloseable", "RetryUnderLimit", 1, ["__ForgeHome"]],
        ["OpenSkills", ["ForgePanel", ...stop], "RetryOpenSkills", 0, ["__ForgeInspect"]],
        ["FinishSkills", "ForgePanelCloseable", "RetryCloseSkills", 0, ["__ForgeHome"], "__ForgeCloseSkills"],
        ["CloseSkills", "ForgePanelCloseable", "RetryCloseSkills", 0, ["__ForgeHome"], "__ForgeFinishSkills"],
        ["OpenGate", ["ForgeChallengePanel", ...stop], "RetryOpenGate", 0, ["__ForgeStartBattle", "__ForgeLeaveGate"]],
        ["LeaveGate", "ForgeGateCloseable", "LeaveGate", 1, ["__ForgeHome"]],
    ]) {
        const name = "__Forge" + key;
        const retry = "__Forge" + source;
        checkRepeat(flow[name], name, wait, retry, 0, after, peer);
        const original = rec[name + "Source"];
        assert.equal(original.box_index ?? 0, box, name);
        if (retry === name) continue;
        const read = rec[retry];
        assert.equal(read.action, undefined);
        assert.equal(read.next, undefined);
        assert.equal(read.all_of[0], original.all_of[box], name);
    }
    const guard = custom_recognition => ({recognition: "Custom", custom_recognition});
    for (const retry of [rec.__ForgeRetryOpenFull, rec.__ForgeRetryOpenBox]) {
        assert.deepEqual(retry.all_of, ["ForgeStorageButton", "__ForgeRetryHome", guard("ForgeSaleReady")]);
    }
    assert.deepEqual(rec.__ForgeRetryOpenSkills.all_of, [
        "ForgeSkillButton", "__ForgeRetryHome",
        {recognition: "Or", any_of: ["ForgeUpgradeArrow", "ForgeUpgradeNew", "ForgeGate"]}, guard("ForgeSameHints"),
    ]);
    assert.deepEqual(rec.__ForgeRetryCloseSkills.all_of, [
        "ForgeSkillOutside", "ForgePanelCloseable", guard("ForgeSamePanel"),
    ]);
    assert.deepEqual(rec.__ForgeRetryHome.all_of, ["ForgeReady", business("ForgeHomeVisible")]);
    assert.deepEqual(rec.__ForgeRetryOpenGate.all_of.slice(0, 3), ["ForgeChallengeButton", "__ForgeRetryHome", "ForgeGate"]);
});

test("铁匠四项提交在回执前遇日切回厅失败，确认之后才恢复正常循环", () => {
    const rule = modules.ArtenaForge;
    const flow = readPipeline("ArtenaForge");
    const submitted = rule.stages.submitted;
    const results = [
        ["Sell", 500, ["__ForgeSold"]],
        ["Claim", 500, ["__ForgeClaimed", "__ForgeHome"]],
        ["Upgrade", 300, ["__ForgeAdvanced"]],
        ["StartBattle", 1000, ["__ForgeWin", "__ForgeLoss"]],
    ];
    assert.equal(submitted?.date, "__ForgeUnconfirmedDate");
    assert.deepEqual(submitted.nodes, results.map(([step]) => "__ForgeWait" + step));
    const stop = flow[submitted.date];
    assert.deepEqual(stop.all_of, ["InDateChange"]);
    assert.equal(stop.custom_action, "SubTask");
    assert.deepEqual(stop.custom_action_param.sub, ["SceneWaitDateHome"]);
    assert.deepEqual(stop.next, ["FailedNode"]);
    assert.equal(stop.on_error, undefined);
    assert.deepEqual(flow[rule.date].next, ["ArtenaForge"]);
    const prefix = (date) => [...businessWait(date), "[JumpBack]ForgeCloseLevel"];
    for (const [step, rate, receipts] of results) {
        const name = "__Forge" + step;
        const wait = "__ForgeWait" + step;
        const node = flow[name];
        if (step === "Claim") assert.equal(node.action, "Click", name);
        else checkRepeat(node, name, "__ForgeRetry" + step, "__ForgeRetry" + step, 0, receipts);
        assert.equal(node.repeat ?? 1, 1, name);
        checkResultRoute(flow, name, "__ForgeRecheck" + step, wait);
        assert.equal(flow[wait].timeout, step === "StartBattle" ? 120000 : undefined, wait);
        assert.equal(flow[wait].rate_limit, rate, wait);
        assert.deepEqual(flow[wait].next, [...prefix(submitted.date), ...receipts], wait);
        for (const receipt of receipts) {
            assert.deepEqual(flow[receipt].next.slice(0, 6), prefix(rule.date), receipt);
        }
        const altered = structuredClone(flow);
        altered[wait].next[2] = rule.date;
        assert.throws(() => expand(JSON.stringify(altered), rule), new RegExp(wait + ".*冲突"));
    }
    for (const [name, conditions] of [
        ["__ForgeFinish", ["ForgeTimeUp", "ForgeReady"]],
        ["__ForgeSold", ["ForgeReady", "ForgeSold"]],
        ["__ForgeClaimed", ["ForgeReady", "ForgeClaimed"]],
        ["__ForgeInspect", ["ForgePanel", "ForgeStableCards"]],
        ["__ForgeAdvanced", ["ForgePanel", "ForgeAdvanced"]],
    ]) {
        const node = flow[name];
        assert.equal(node.recognition, "And", name);
        assert.deepEqual(node.all_of, [...conditions], name);
        assert.equal(node.box_index ?? 0, 0, name);
        assert.equal(node.inverse ?? false, false, name);
        assert.equal(node.action, undefined, name);
    }
    assert.equal(flow.__ForgeSell.custom_recognition, "ForgeInput");
    const rec = resource("ArtenaForge/Recognition");
    assert.deepEqual(rec.__ForgeFeverSource.all_of, ["ForgeCharged", "__ForgeFeverHome"]);
    assert.deepEqual(rec.__ForgeFeverHome.all_of, ["__ForgeRetryHome", "InBusinessInputClear"]);
    assert.deepEqual(flow.__ForgeFever.next, flow.__ForgeProgress.next);
    assert.equal(flow.__ForgeWaitFever, undefined);
    assert.deepEqual(rec.__ForgeSellSource.all_of, [
        "ForgeSellButton", "ForgeStorageTitle",
    ]);
    assert.deepEqual(rec.__ForgeUnderLimitSource.all_of, [
        "ForgeBox", "SceneTouchToClose", "ForgeBoxCount", "ForgeBelowThreshold",
    ]);
    assert.deepEqual(rec.__ForgeRetryUnderLimit.all_of, [
        "SceneTouchToClose", "ForgeBoxCloseable", "ForgeBelowThreshold",
    ]);
    for (const name of ["ForgeBoxDue", "ForgeBelowThreshold", "ForgeSold"]) {
        assert.equal(rec[name].custom_recognition, name);
    }
});

test("导航补点不允许在公共弹窗、独立登录或日切期间继续", () => {
    for (const stop of [
        "InLogin",
        "InDateChange",
        "InForgeCommonPopup",
    ]) {
        const flow = readPipeline("ArtenaForge");
        const param = flow.__ForgeOpenGate.custom_action_param;
        param.wait_nodes = param.wait_nodes.filter((x) => x !== stop);
        assert.throws(() => expand(JSON.stringify(flow), modules.ArtenaForge), new RegExp("补点停止条件缺少 " + stop));
    }
});
