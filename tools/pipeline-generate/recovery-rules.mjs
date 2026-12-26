// 任务名和入口必须同时匹配，避免新增任务借用旧入口而漏检。
export const exceptions = {
    AndroidOpenGame: {entry: "OpenGameToHome", reason: "启动游戏并进入大厅"},
    CloseGame: {entry: "CloseGame", reason: "应用关闭"},
};

export const sceneTestExceptions = {
    SceneMailboxTest: {entry: "SceneEnterMailbox", reason: "导航测试"},
    SceneSecretShopTest: {entry: "SceneEnterSecretShop", reason: "导航测试"},
};

// 默认管理模块目录下的 Flow.json。普通识别等待自动继承，输入和特殊等待按阶段确认一次。
export const modules = {
    Forest: {
        entry: "ForestStart",
        date: "__ForestDateResume",
        popup: true,
        // 导航和每次动作的出口都直接进入同一复核节点，动作失败也不能重新提交。
        skip: [
            "__ForestNavigate",
            "__ForestRecheck",
            "__ForestClosePenguin",
            "__ForestClaimPenguin",
            "__ForestCloseFlower",
            "__ForestClaimFlower",
            "__ForestCloseMola",
            "__ForestClaimMola",
            "__ForestCare",
        ],
        stages: {
            navigate: {nodes: ["ForestStart"]},
            verify: {nodes: ["__ForestScan"]},
        },
    },
    DailyFreeSummon: {
        entry: "DailyFreeSummon",
        date: "__SummonDate",
        popup: true,
        // 纯过渡和终止分支不展开，抽取与动画输入的 on_error 同样只进入等待。
        skip: [
            "__SummonPaid",
            "__SummonSetup",
            "__SummonWishPrompt",
            "__SummonDraw",
            "__SummonTap",
            "__SummonExit",
            "__SummonRecheckDraw",
            "__SummonRecheckTap",
        ],
        stages: {
            navigate: {nodes: ["DailyFreeSummon", "__SummonEnter", "__SummonChoose"]},
            submitted: {
                date: "__SummonUnconfirmedDate",
                nodes: ["__SummonWait", "__SummonRecheck", "__SummonInterval"],
            },
            confirmed: {
                date: "__SummonFinishDate",
                nodes: ["__SummonLogArtifact", "__SummonLogHero", "__SummonDismissVoice", "__SummonReturn"],
            },
        },
    },
    // 世界首领战遇到明确异常即停，网络菱形只能等消失。提交失败和成功共用回执等待。
    WorldBoss: {
        entry: "WorldBossStart",
        interrupt: "__WorldBossInterrupted",
        network: "__WorldBossLoading",
        date: "__WorldBossDate",
        skip: [
            "__WorldBossLoading",
            "__WorldBossLaunch",
            "__WorldBossSkip",
            "__WorldBossSkipExhausted",
            "__WorldBossOpen",
            "__WorldBossRecheckLaunch",
            "__WorldBossRecheckOpen",
        ],
        stages: {
            navigate: {
                nodes: [
                    "WorldBossStart",
                    "__WorldBossExit",
                ],
            },
            prepare: {
                nodes: [
                    "__WorldBossChooseTwo",
                    "__WorldBossChooseOne",
                    "__WorldBossCompose",
                    "__WorldBossConfigure",
                ],
            },
            submit: {
                nodes: [
                    "__WorldBossFirst",
                    "__WorldBossLast",
                ],
            },
            settlement: {
                nodes: [
                    "__WorldBossLoot",
                    "__WorldBossSettle",
                ],
            },
        },
    },
    // 双入口共享策略。重启、失败及无条件过渡不插入识别。
    // 提交节点成功和失败均转到同一回执等待，不允许从 on_error 重发。
    Arena: {
        entries: {ArenaNpc: "ArenaNpcStart", ArenaPvp: "ArenaPvpStart"},
        interrupt: "__ArenaInterrupted",
        network: "SceneArenaWaitNetworkExit",
        popup: true,
        date: "__ArenaDateResume",
        skip: [
            "ArenaNpcStart",
            "ArenaPvpStart",
            "__ArenaInterrupted",
            "__ArenaRecover",
            "__ArenaBlockedResult",
            "__ArenaNpcStart",
            "__ArenaPvpStart",
            "__ArenaMissingHeroConfirm",
            "__ArenaEquipConfirm",
            "__ArenaBuyFriendship",
            "__ArenaBuySky",
            "__ArenaRefreshFree",
            "__ArenaRefreshGold",
            "__ArenaFlagGone",
            "__ArenaCheckRecovery",
            "__ArenaRecheckLaunch",
            "__ArenaRecheckRefresh",
            "__ArenaRecheckPurchase",
        ],
        stages: {
            navigate: {
                nodes: [
                    "ArenaNpc",
                    "ArenaPvp",
                    "__ArenaNpcPick",
                    "__ArenaNpcChallenge",
                    "__ArenaDisableQuick",
                    "__ArenaPvpPrepare",
                    "__ArenaFirst",
                    "__ArenaCheckFirst",
                    "__ArenaSecond",
                    "__ArenaCheckSecond",
                    "__ArenaThird",
                    "__ArenaCheckThird",
                    "__ArenaRefresh",
                    "__ArenaSelectSky",
                ],
            },
            submit: {
                nodes: [
                    "__ArenaWaitLaunch",
                    "__ArenaWaitPurchase",
                    "__ArenaWaitRefresh",
                    "__ArenaFlagStillVisible",
                ],
            },
            settle: {
                nodes: [
                    "__ArenaEnableAuto",
                    "__ArenaQuickWon",
                    "__ArenaWon",
                    "__ArenaLost",
                    "__ArenaFlagOffer",
                ],
            },
            verify: {
                nodes: [
                    "__ArenaVerifyBattle",
                    "__ArenaVerifyLoss",
                    "__ArenaVerifyWin",
                    "__ArenaVerifyGroup",
                ],
            },
            exit: {
                nodes: [
                    "__ArenaCancelRefresh",
                    "__ArenaCancelFlags",
                    "__ArenaBackFromTeam",
                    "__ArenaLeaveList",
                    "__ArenaUnverifiedFlags",
                ],
                date: "__ArenaDateFinish",
            },
        },
    },
    // 子链先交还唯一的回跳，保留主线的教学、战败和已确认胜利优先级。
    EpisodePush: {
        entry: "EpisodePushStart",
        files: [
            "Push.json",
            "Battle.json",
            "Settlement.json",
            "Settings.json",
        ],
        date: "__EpisodeDateSeek",
        popup: true,
        skip: [
            "EpisodePushStart",
            "EpisodePush",
            "EpisodeUp",
            "EpisodeDown",
            "EpisodeStart",
            "EpisodeConfirmMissingHero",
            "EpisodeConfirmEquipment",
            "__EpisodeRecheckWarning",
            "EpisodeAcceptWarning",
            "EpisodeAdvanced",
            "EpisodeTutorialStop",
            "EpisodeStoryObserved",
            "EpisodeStoryAlreadyChecked",
            "EpisodeHomeAfterDefeat",
            "EpisodeRewardsArrived",
            "__EpisodeVictoryGone",
            "EpisodeSetSpeed",
            "EpisodeSetAuto",
            "__EpisodeDateEnter",
            // 严格连续两帧，受遮挡回到战斗等待重新采样，禁止 JumpBack。
            "EpisodeVictoryCandidate",
        ],
        stages: {
            seek: {
                nodes: [
                    "EpisodeSeek",
                    "EpisodePrepare",
                    "EpisodeContinueSupport",
                ],
                beforePopup: ["[JumpBack]SceneSkipTutorial"],
            },
            story: {
                nodes: ["EpisodeReadStory"],
                beforePopup: [
                    "[JumpBack]SceneSkipTutorial",
                    "EpisodeStoryObserved",
                ],
                date: "__EpisodeDateSubmitted",
            },
            battle: {
                nodes: ["EpisodeWaitBattleResult"],
                beforeDate: "[Anchor]EpisodeDatePending",
                beforePopup: [
                    "[JumpBack]SceneSkipTutorial",
                    "EpisodeDefeatStop",
                    "EpisodeVictoryCandidate",
                ],
                date: "__EpisodeDateSubmitted",
            },
            won: {
                nodes: ["EpisodeVictoryConfirmed"],
                beforePopup: ["EpisodeRewardsArrived"],
                date: "__EpisodeDateSubmitted",
            },
            dismiss: {nodes: ["EpisodeDismissVictory"], date: "__EpisodeDateSubmitted"},
            settle: {
                nodes: [
                    "EpisodeSettlement",
                    "EpisodeStoryReturn",
                ],
                beforeDate: "[Anchor]EpisodeDatePending",
                beforePopup: ["[JumpBack]SceneSkipTutorial"],
                date: "__EpisodeDateSubmitted",
            },
            verify: {
                nodes: ["__EpisodeReconcile"],
                beforePopup: ["[JumpBack]SceneSkipTutorial"],
                date: "__EpisodeDateSubmitted",
            },
            child: {
                nodes: [
                    "EpisodeConfirmStory",
                    "EpisodeSkipStory",
                    "EpisodeCancelSupporter",
                    "EpisodeConfirmMvp",
                    "EpisodeConfirmJoin",
                ],
                date: "__EpisodeDateUnwind",
            },
            defeat: {
                nodes: [
                    "EpisodeDefeatStop",
                    "EpisodeReturnHome",
                ],
                date: "__EpisodeDateDefeat",
            },
        },
    },
    SecretShop: {
        popup: true,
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
    ShopEnergy: {
        files: [
            "Flow.json",
            "Search.json",
        ],
        entry: "ShopEnergy",
        popup: true,
        date: "__ShopEnergyDate",
        stages: {
            navigate: {
                nodes: [
                    "ShopEnergy",
                    "__ShopEnergyOpen",
                    "__ShopEnergyToGeneral",
                    "__ShopEnergyToExchange",
                ],
            },
            select: {
                nodes: [
                    "__ShopEnergyFriendship",
                    "__ShopEnergyOpenThree",
                    "__ShopEnergyOpenTwo",
                    "__ShopEnergyOpenOne",
                    "__ShopEnergyMax",
                    "__ShopEnergyPlus",
                ],
            },
            purchase: {
                nodes: [
                    "__ShopEnergyFree",
                    "__ShopEnergyBuyFriendship",
                    "__ShopEnergyBuySingle",
                    "__ShopEnergyBuyOne",
                    "__ShopEnergyBuyTwo",
                    "__ShopEnergyBuyMax",
                ],
            },
            settle: {nodes: ["__ShopEnergyCloseReward"]},
            search: {
                nodes: [
                    "__ShopEnergyFindGeneral",
                    "__ShopEnergyFindExchange",
                    "__ShopEnergyFindFree",
                    "__ShopEnergyFindFriendship",
                    "__ShopEnergyCheckFriendship",
                    "__ShopEnergyFindConquest",
                    "__ShopEnergyCheckConquest",
                    "__ShopEnergyResetSide",
                    "__ShopEnergyRewindSide",
                    "__ShopEnergyScanSide",
                    "__ShopEnergySideEnd",
                    "__ShopEnergyResetShelf",
                    "__ShopEnergyRewindShelf",
                    "__ShopEnergyScanShelf",
                    "__ShopEnergyShelfEnd",
                ],
            },
        },
    },
    ArtenaForge: {
        popup: true,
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
