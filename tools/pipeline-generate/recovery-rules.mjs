// 任务名和入口必须同时匹配，避免新增任务借用旧入口而漏检。
export const exceptions = {
    AndroidOpenGame: {entry: "OpenGame", reason: "应用启动"},
    CloseGame: {entry: "CloseGame", reason: "应用关闭"},
    SceneHomeTest: {entry: "SceneAnyEnterHome", reason: "回厅测试"},
    SceneMailboxTest: {entry: "SceneEnterMailbox", reason: "导航测试"},
    SceneSecretShopTest: {entry: "SceneEnterSecretShop", reason: "导航测试"},
    ArenaNpc: {entry: "ArenaNpcStart", reason: "待迁移：竞技场断线、购旗和结算"},
    ArenaPvp: {entry: "ArenaPvpStart", reason: "待迁移：竞技场选敌、刷新和结算"},
    EpisodePush: {entry: "EpisodePushStart", reason: "待迁移：主线推进、战败和结算"},
};

// 默认管理模块目录下的 Flow.json。普通识别等待自动继承，输入和特殊等待按阶段确认一次。
export const modules = {
    SecretShop: {
        entry: "SecretShopStart",
        date: "__SecretShopDateChange",
        skip: ["SecretShopStart"],
        stages: {
            navigate: {
                nodes: [
                    "SecretShop",
                    "__SecretShopReenter",
                    "__SecretShopRestart",
                ],
            },
            scan: {
                nodes: [
                    "__SecretShopAlign",
                    "__SecretShopSlide",
                    "__SecretShopRetrySlide",
                    "__SecretShopLastSlide",
                    "__SecretShopShowRed",
                ],
            },
            resume: {
                nodes: [
                    "__SecretShopTopReady",
                    "__SecretShopFresh",
                    "__SecretShopBottomReady",
                ],
                beforeDate: "[Anchor]SecretShopResumeScan",
            },
            refresh: {
                nodes: [
                    "__SecretShopOpenRefresh",
                    "__SecretShopConfirmRefresh",
                ],
            },
            purchase: {
                nodes: [
                    "__SecretShopBookBuy",
                    "__SecretShopBookPay",
                    "__SecretShopMedalBuy",
                    "__SecretShopMedalPay",
                    "__SecretShopPointsBuy",
                    "__SecretShopPointsPay",
                ],
                date: "__SecretShopDateExitPurchase",
            },
        },
    },
    ArtenaForge: {
        entry: "ArtenaForgeStart",
        date: "__ForgeDateChange",
        skip: ["ArtenaForgeStart"],
        // 关闭升级遮挡后重认原页面，不改变生产和战斗阶段。
        jumpBack: ["ForgeCloseLevel"],
        stages: {
            navigate: {
                nodes: [
                    "ArtenaForge",
                    "__ForgeOpenFull",
                    "__ForgeOpenBox",
                    "__ForgeUnderLimit",
                ],
            },
            produce: {
                nodes: [
                    "__ForgeSell",
                    "__ForgeClaim",
                    "__ForgeFever",
                ],
            },
            skills: {
                nodes: [
                    "__ForgeOpenSkills",
                    "__ForgeUpgrade",
                    "__ForgeFinishSkills",
                    "__ForgeCloseSkills",
                ],
            },
            battle: {
                nodes: [
                    "__ForgeOpenGate",
                    "__ForgeStartBattle",
                    "__ForgeWin",
                    "__ForgeLoss",
                    "__ForgeLeaveGate",
                ],
            },
        },
    },
};
