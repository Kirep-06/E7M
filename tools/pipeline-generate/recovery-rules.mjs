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
    DimensionalExploration: {
        skip: ["__ExploreUnknown", "__ExploreRetryEntry"],
        entry: "DimensionalExplorationStart",
        wake: {disabled: true, reason: "暂未上线，独立回归模块"},
        files: [
            "Flow.json",
            "Lobby.json",
            "Recruit.json",
            "Map.json",
            "Battle.json",
            "Settlement.json",
            "Shop.json",
            "Rewards.json",
            "Event.json",
        ],
        date: "__ExploreDate",
        popup: true,
        jumpBack: [
            "__ExploreFighting",
            "__ExploreReadEvent",
        ],
        stages: {
            entry: {nodes: ["DimensionalExplorationStart"]},
            lobby: {
                nodes: [
                    "__ExploreOpenBattle",
                    "__ExploreOpenCard",
                    "__ExploreOpenPortal",
                    "__ExploreResumeRun",
                    "__ExploreOpenStages",
                    "__ExploreScrollStages",
                    "__ExplorePickFirst",
                    "__ExploreConfirmStage",
                ],
            },
            recruit: {
                nodes: [
                    "__ExploreStart",
                    "__ExploreAgain",
                    "__ExploreContractCard",
                    "__ExploreChooseTheme",
                    "__ExploreOpenSlot",
                    "__ExploreFilterList",
                    "__ExploreSelectElement",
                    "__ExploreCloseFilter",
                    "__ExploreScrollForward",
                    "__ExploreScrollBack",
                    "__ExplorePickHero",
                    "__ExploreHire",
                    "__ExploreFallback",
                    "__ExploreCostReturn",
                    "__ExploreJoin",
                ],
            },
            route: {
                nodes: [
                    "__ExploreMap",
                    "__ExploreResumeMap",
                    "__ExploreResumeSupply",
                    "__ExploreResumeRoom",
                    "__ExploreEnterBattle",
                    "__ExploreEnterElite",
                    "__ExploreEnterBoss",
                    "__ExploreEnterRest",
                    "__ExploreEnterSupply",
                    "__ExploreEnterEvent",
                    "__ExploreEnterShop",
                ],
            },
            battle: {
                nodes: [
                    "__ExploreBeginBattle",
                    "__ExploreAuto",
                    "__ExploreSkipStory",
                    "__ExploreConfirmStory",
                ],
            },
            settle: {
                nodes: [
                    "__ExploreDefeat",
                    "__ExploreScore",
                ],
            },
            offer: {
                nodes: [
                    "__ExploreCancelPurchase",
                    "__ExploreOpenOffer",
                ],
            },
            purchased: {
                nodes: [
                    "__ExploreBuy",
                    "__ExploreClosePurchase",
                    "__ExplorePurchaseShelf",
                    "__ExploreCheckBalance",
                    "__ExploreExitBought",
                    "__ExploreExitShop",
                    "__ExploreConfirmExit",
                ],
            },
            rewards: {
                nodes: [
                    "__ExploreRestRank",
                    "__ExploreReadRank",
                    "__ExploreSelectedRank",
                    "__ExplorePickRank",
                    "__ExplorePromote",
                    "__ExploreCompletedRank",
                    "__ExploreCloseRank",
                    "__ExploreLeaveRest",
                    "__ExploreCancelSupply",
                    "__ExploreSupplyLoot",
                    "__ExploreSupplyPopup",
                    "__ExploreReadLoot",
                    "__ExploreLeaveSupply",
                    "__ExploreConfirmSupply",
                    "__ExploreSelectedLoot",
                    "__ExplorePickLoot",
                    "__ExploreTakeLoot",
                    "__ExploreCloseLoot",
                    "__ExploreCloseLevel",
                    "__ExploreBattleLoot",
                    "__ExploreBattleRank",
                    "__ExploreContinueBattle",
                    "__ExploreSkipTicket",
                    "__ExploreDiscard",
                    "__ExploreEventRank",
                    "__ExploreAfterRank",
                ],
            },
            event: {
                nodes: [
                    "__ExploreChooseEvent",
                    "__ExploreCancelWarning",
                    "__ExploreNarration",
                    "__ExplorePickDeparture",
                    "__ExploreExecuteDeparture",
                    "__ExploreConfirmDeparture",
                    "__ExploreFill",
                    "__ExploreConsume",
                ],
            },
        },
    },
    Mailbox: {
        entries: {MailboxClaimAll: "MailboxClaimAll"},
        wake: {target: "__MailboxStart"},
        popup: true,
        date: "__MailboxDate",
        // 点击正常返回及报错均只转交同一个结果等待。
        skip: [
            "__MailboxClaim",
            "__MailboxConfirm",
            "__MailboxClose",
            "__MailboxRecoverList",
            "__MailboxRecoverPending",
            "__MailboxRecoverSubmitted",
            "__MailboxRecheckClaim",
            "__MailboxRecheckConfirm",
            "__MailboxRecheckClose",
        ],
        stages: {
            navigate: {nodes: ["__MailboxStart"]},
            pending: {
                date: "__MailboxDatePending",
                nodes: [
                    "__MailboxAwaitConfirm",
                    "__MailboxRecheck",
                ],
            },
            submitted: {date: "__MailboxDateSubmitted", nodes: ["__MailboxResult"]},
            finish: {date: "__MailboxDateFinish", nodes: ["__MailboxAwaitList"]},
        },
    },
    EquipmentEnhance: {
        entry: "EquipmentEnhanceStart",
        wake: {disabled: true, reason: "暂未上线，独立回归模块"},
        date: "__EquipmentDate",
        jumpBack: ["__EquipmentClosePowderRefund"],
        stages: {
            navigate: {
                nodes: [
                    "EquipmentEnhanceStart",
                    "__EquipmentStartItem",
                    "__EquipmentSelect",
                ],
            },
            prepare: {
                nodes: [
                    "__EquipmentEvaluate",
                    "__EquipmentAuto",
                    "__EquipmentTier",
                    "__EquipmentSale",
                ],
            },
            submitted: {
                nodes: [
                    "__EquipmentSubmit",
                    "__EquipmentClosePowderRefund",
                    "__EquipmentConfirm",
                ],
            },
            confirmed: {
                nodes: [
                    "__EquipmentBack",
                    "__EquipmentReturned",
                ],
            },
        },
    },
    Forest: {
        entry: "ForestStart",
        wake: {target: "__ForestStart"},
        date: "__ForestDateResume",
        popup: true,
        // 领取和照料各自转入专属结果等待，动作报错仅转接，不重新提交。
        skip: [
            "__ForestNavigate",
            "__ForestCareDisabled",
            "__ForestMolaResting",
            "__ForestRecheckPenguin",
            "__ForestRecheckFlower",
            "__ForestRecheckMola",
            "__ForestRecheckCare",
            "__ForestClosePenguin",
            "__ForestClaimPenguin",
            "__ForestCloseFlower",
            "__ForestClaimFlower",
            "__ForestCloseMola",
            "__ForestClaimMola",
            "__ForestCare",
            "__ForestCareResume",
            "__ForestCareFrom0",
            "__ForestCareFrom1",
            "__ForestCareFrom2",
            "__ForestCareTo1",
            "__ForestCareTo2",
            "__ForestCareTo3",
        ],
        stages: {
            navigate: {nodes: ["__ForestStart"]},
            verify: {nodes: ["__ForestScan"]},
            pending: {
                date: "__ForestUnconfirmedDate",
                nodes: [
                    "__ForestAwaitPenguin",
                    "__ForestAwaitFlower",
                    "__ForestAwaitMola",
                    "__ForestCareDispatch",
                    "__ForestAwaitCare",
                ],
            },
        },
    },
    DailyFreeSummon: {
        entry: "DailyFreeSummon",
        wake: {target: "__SummonStart"},
        date: "__SummonDate",
        popup: true,
        // 纯过渡和终止分支不展开，抽取的 on_error 只进入结果等待。
        skip: [
            "__SummonPaid",
            "__SummonSetup",
            "__SummonWishPrompt",
            "__SummonDraw",
            "__SummonExit",
            "__SummonRecheckDraw",
        ],
        stages: {
            navigate: {nodes: ["__SummonStart", "__SummonEnter", "__SummonScroll"]},
            choose: {date: "__SummonUnconfirmedDate", relogin: "__SummonDateRelogin", nodes: ["__SummonChoose"]},
            submitted: {
                date: "__SummonUnconfirmedDate",
                nodes: ["__SummonWait"],
            },
            confirmed: {
                date: "__SummonFinishDate",
                nodes: ["__SummonLogArtifact", "__SummonLogHero", "__SummonDismissVoice", "__SummonReturn"],
            },
        },
    },
    // 世界首领按所在轮次恢复，提交失败和成功共用回执等待。
    WorldBoss: {
        entry: "WorldBossStart",
        wake: {target: "WorldBoss"},
        popup: true,
        date: "__WorldBossDate",
        skip: [
            "WorldBoss",
            "__WorldBossUnknown",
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
                    "__WorldBossAwaitCount",
                    "__WorldBossChooseTwo",
                ],
            },
            one: {
                relogin: "__WorldBossOneRelogin",
                nodes: [
                    "__WorldBossChooseOne",
                    "__WorldBossFirstReceipt",
                ],
            },
            empty: {relogin: "__WorldBossEmptyRelogin", nodes: ["__WorldBossLastReceipt"]},
            exit: {beforePopup: ["[JumpBack]SceneCloseGuildSupportReceipt", "[JumpBack]SceneCloseGuildSignInReceipt"], relogin: "__WorldBossExitRelogin", nodes: ["__WorldBossExit"]},
            first: {relogin: "__WorldBossFirstRelogin", nodes: ["__WorldBossFirst"]},
            last: {relogin: "__WorldBossLastRelogin", nodes: ["__WorldBossLast"]},
            prepare: {
                date: "__WorldBossRoundDate",
                relogin: "__WorldBossPrepareRelogin",
                nodes: [
                    "WorldBossRound",
                    "__WorldBossCompose",
                    "__WorldBossConfigure",
                    "__WorldBossFilled",
                ],
            },
            settlement: {
                date: "__WorldBossRoundDate",
                relogin: "__WorldBossRoundRelogin",
                nodes: [
                    "__WorldBossWaitBattle",
                    "__WorldBossWaitRewards",
                    "__WorldBossWaitLoot",
                    "__WorldBossLoot",
                    "__WorldBossSettle",
                ],
            },
        },
    },
    // 双入口共享策略。重启、失败及无条件过渡不插入识别。
    // 购旗和开战复用原按钮补点，换组开窗和确认各输入一次。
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
            "__ArenaHomeResume",
        ],
        stages: {
            navigate: {
                nodes: [
                    "ArenaNpc",
                    "ArenaPvp",
                    "__ArenaPvpList",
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
                    "__ArenaRefreshWatch",
                    "__ArenaChanged",
                    "__ArenaSelectSky",
                ],
            },
            submit: {
                nodes: [
                    "__ArenaNpcStart",
                    "__ArenaPvpStart",
                    "__ArenaMissingHeroConfirm",
                    "__ArenaEquipConfirm",
                    "__ArenaBuyFriendship",
                    "__ArenaBuySky",
                    "__ArenaRefreshFree",
                    "__ArenaRefreshGold",
                ],
            },
            settle: {
                nodes: [
                    "__ArenaAutoOn",
                    "__ArenaEnableAuto",
                    "__ArenaQuickWon",
                    "__ArenaWon",
                    "__ArenaLost",
                    "__ArenaFlagOffer",
                ],
            },
            recover: {
                nodes: ["__ArenaCheckRecovery", "__ArenaCheckWin", "__ArenaCheckLoss"],
            },
            exit: {
                nodes: [
                    "__ArenaCancelRefresh",
                    "__ArenaCancelFlags",
                    "__ArenaBackFromTeam",
                    "__ArenaLeaveList",
                ],
                date: "__ArenaDateFinish",
            },
        },
    },
    // 子链先交还唯一的回跳，保留主线的教学、战败和已确认胜利优先级。
    EpisodePush: {
        entry: "EpisodePushStart",
        wake: {sub: "ScenePrepareEpisodeStart"},
        files: [
            "Push.json",
            "Battle.json",
            "Settlement.json",
            "Settings.json",
            "Starter.json",
        ],
        date: "__EpisodeDateSeek",
        popup: ["SceneCloseBuffEffects", "SceneCloseStoryReward", "SceneCloseClickNotice"],
        skip: [
            "EpisodePushStart",
            "EpisodeStarterUnlocked",
            "EpisodeStarterCast",
            "EpisodePush",
            "EpisodeUp",
            "EpisodeDown",
            "EpisodeStart",
            "EpisodeConfirmMissingHero",
            "EpisodeConfirmEquipment",
            "EpisodeAcceptWarning",
            // 同一轮胜利复核只认连续两帧，转场或报错只回到只读核验。
            "__EpisodeCheckVictory",
            "__EpisodeInCombat",
            "__EpisodeIntro",
            "__EpisodeSubmitExpired",
            "__EpisodeDeadlineCheck",
            "__EpisodeWaitExpired",
            "__EpisodeRestartUnknown",
            "__EpisodeTimeout",
            "__EpisodeTitle",
            "__EpisodeDefeatTitle",
            "__EpisodeResetAfterRecovery",
            "__EpisodeResetStage",
            "EpisodeAdvanced",
            "EpisodeTutorialStop",
            "EpisodeStoryObserved",
            "EpisodeHomeAfterDefeat",
            "EpisodeRewardsArrived",
            "EpisodeReturnFromHome",
            "__EpisodeVictoryGone",
            "EpisodeSetSpeed",
            "EpisodeSetAuto",
            "__EpisodeDateEnter",
            "__EpisodeResumeSeek",
            "__EpisodeRecheckStart",
            // 严格连续两帧，受遮挡回到战斗等待重新采样，禁止 JumpBack。
            "EpisodeVictoryCandidate",
            "EpisodeGoldCandidate",
            "EpisodeDismissGold",
            // 输入、导航或清理成功后才交给对应纯等待阶段，执行错误不触发重启。
            "EpisodeReadStory", "EpisodePrepare", "EpisodeContinueSupport",
            "__EpisodeReconcile", "EpisodeVictoryConfirmed", "EpisodeDismissVictory",
        ],
        stages: {
            seek: {
                nodes: ["EpisodeSeek"],
                beforePopup: ["[JumpBack]SceneSkipTutorial"],
            },
            prepare: {
                nodes: [
                    "__EpisodeWaitSupport",
                    "__EpisodeWaitTeam",
                ],
                beforePopup: ["[JumpBack]SceneSkipTutorial"],
                date: "__EpisodeDateSubmitted",
            },
            story: {
                nodes: ["__EpisodeWaitStory"],
                beforePopup: [
                    "[JumpBack]SceneSkipTutorial",
                    "EpisodeStoryObserved",
                ],
                date: "__EpisodeDateSubmitted",
            },
            start: {
                nodes: ["__EpisodeAwaitStart"],
                beforePopup: [
                    "EpisodeDefeatStop",
                    "__EpisodeCheckVictory",
                    "__EpisodeInCombat",
                    "__EpisodeSubmitExpired",
                    "[JumpBack]SceneSkipTutorial",
                ],
                date: "__EpisodeDateSubmitted",
            },
            receipt: {
                nodes: ["__EpisodeAwaitReceipt"],
                popup: false,
                date: "__EpisodeDateSubmitted",
            },
            battle: {
                nodes: ["EpisodeWaitBattleResult"],
                beforeDate: "[Anchor]EpisodeDatePending",
                beforePopup: [
                    "[JumpBack]SceneSkipTutorial",
                    "EpisodeDefeatStop",
                    "EpisodeVictoryCandidate",
                    "EpisodeGoldCandidate",
                ],
                date: "__EpisodeDateSubmitted",
            },
            won: {
                nodes: ["__EpisodeWaitVictory"],
                beforePopup: ["EpisodeRewardsArrived"],
                date: "__EpisodeDateSubmitted",
            },
            dismiss: {nodes: ["__EpisodeWaitVictoryExit", "__EpisodeWaitGoldReceipt"], date: "__EpisodeDateSubmitted"},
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
                nodes: ["__EpisodeWaitReconcile"],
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
        wake: {nodes: ["__SecretShopPrepare"]},
        date: "__SecretShopDateChange",
        skip: ["SecretShopStart", "__SecretShopPrepare", "__SecretShopSlideFailed"],
        stages: {
            navigate: {
                nodes: [
                    "SecretShop",
                ],
            },
            scan: {
                nodes: [
                    "__SecretShopAlign",
                    "__SecretShopShowRed",
                ],
            },
            slide: {
                nodes: [
                    "__SecretShopSlide",
                    "__SecretShopRetrySlide",
                    "__SecretShopLastSlide",
                    "__SecretShopRecheckSlide",
                    "__SecretShopRecheckRetrySlide",
                    "__SecretShopRecheckLastSlide",
                ],
                date: "__SecretShopUnconfirmedDate",
            },
            resume: {
                nodes: [
                    "__SecretShopTopReady",
                    "__SecretShopFresh",
                    "__SecretShopBottomReady",
                ],
                beforeDate: "[Anchor]SecretShopAfterDate",
            },
            purchase: {
                nodes: [
                    "__SecretShopBookBuy",
                    "__SecretShopMedalBuy",
                    "__SecretShopPointsBuy",
                    "__SecretShopBookPay",
                    "__SecretShopMedalPay",
                    "__SecretShopPointsPay",
                ],
                date: "__SecretShopDateExitPurchase",
            },
            submitted: {
                nodes: [
                    "__SecretShopOpenRefresh",
                    "__SecretShopConfirmRefresh",
                ],
                date: "__SecretShopUnconfirmedDate",
            },
        },
    },
    ShopEnergy: {
        files: [
            "Flow.json",
            "Search.json",
        ],
        entry: "ShopEnergy",
        wake: {target: "__ShopEnergyStart"},
        popup: true,
        date: "__ShopEnergyDate",
        stages: {
            navigate: {
                nodes: [
                    "__ShopEnergyStart",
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
                date: "__ShopEnergyUnconfirmedDate",
            },
            free: {
                nodes: [
                    "__ShopEnergyFree",
                    "__ShopEnergyFreeUnavailable",
                ],
                date: "__ShopEnergyUnconfirmedDate",
            },
            purchase: {
                nodes: [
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
                    "__ShopEnergyFindConquest",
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
        popupWait: "InForgeCommonPopup",
        entry: "ArtenaForgeStart",
        date: "__ForgeDateChange",
        // 只在提交动作上处理控制器报错，成功与报错都进入同一个结果等待。
        skip: [
            "ArtenaForgeStart",
            "__ForgeSell",
            "__ForgeRecheckSell",
            "__ForgeClaim",
            "__ForgeRecheckClaim",
            "__ForgeUpgrade",
            "__ForgeRecheckUpgrade",
            "__ForgeStartBattle",
            "__ForgeRecheckStartBattle",
        ],
        // 关闭升级遮挡后重认原页面，不改变生产和战斗阶段。
        jumpBack: ["ForgeCloseLevel"],
        stages: {
            navigate: {
                nodes: [
                    "ArtenaForge",
                    "__ForgeFever",
                    "__ForgeOpenFull",
                    "__ForgeOpenBox",
                    "__ForgeUnderLimit",
                ],
            },
            submitted: {
                date: "__ForgeUnconfirmedDate",
                nodes: [
                    "__ForgeWaitSell",
                    "__ForgeWaitClaim",
                    "__ForgeWaitUpgrade",
                    "__ForgeWaitStartBattle",
                ],
            },
            skills: {
                nodes: [
                    "__ForgeOpenSkills",
                    "__ForgeFinishSkills",
                    "__ForgeCloseSkills",
                ],
            },
            battle: {
                nodes: [
                    "__ForgeOpenGate",
                    "__ForgeWin",
                    "__ForgeLoss",
                    "__ForgeLeaveGate",
                ],
            },
        },
    },
};
