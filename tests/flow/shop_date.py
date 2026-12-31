"""Date rollover at observable boundaries of the production SecretShopStart task."""


def add_cases(shop):
    steps = shop["steps"]
    rollover = ["dateChange", "dateBlack", "dateEarly", "dateSignIn"]
    resume = ["openShop", "sold", "refresh", "confirm", "sold", "back", "home"]
    scan = "__SecretShopDateChange"
    slide = "__SecretShopUnconfirmedDate"
    purchase = "__SecretShopDateExitPurchase"

    def after(key, node):
        name = key + "After" + node
        steps[name] = {"image": steps[key]["image"], "afterNode": node}
        return name

    def add(name, before, recovery, tail=resume, *, item="Book", purchases=0, limit=1, **options):
        shop["cases"].append({
            "name": "shop-date-" + name,
            **({"book": "Yes"} if item == "Book" else {"item": item}),
            "steps": before + rollover + tail,
            "expectedNodes": [recovery, "__ScenePrivateDateClose", "__ScenePrivateSignInConfirm"],
            "refreshes": limit, "purchases": purchases, **options,
        })

    add("start", [], "SceneRecoverDateChange")
    add("from-sanctuary", ["sanctuaryExit"], "SceneRecoverDateChange")
    add("enter", ["openShop"], "__ScenePrivateDateToSecretShop")
    add("enter-network", ["openShop", "network"], "__ScenePrivateDateToSecretShop")
    add("arrived", ["openShop", after("sold", "SecretShop")], scan)
    add("align", ["align"], scan)
    add("align-retry", ["align", "retryAlign"], scan)
    add("top", [after("offer", "__SecretShopTopReady")], scan)
    add("bottom", ["sold", after("refresh", "__SecretShopBottomReady")], scan)
    add("slide-network", ["sold", "network"], slide)
    add("slide-retry", ["sold"] * 2, slide)
    add("slide-last", ["sold"] * 3, slide)
    add("reserved", ["sold", after("refresh", "__SecretShopRefresh")], scan)
    for name, extra in (("open", []), ("open-retry", ["retryOpenRefresh"]), ("open-network", ["network"])):
        add("refresh-" + name, ["sold", "refresh", *extra], slide, interruptedOpen=True)
    refreshed = ["sold", "refresh", "confirm"]
    for name, extra in (("confirm", []), ("confirm-retry", ["retryConfirm"]), ("confirm-network", ["network"])):
        add("refresh-" + name, refreshed + extra, slide, limit=2, interruptedConfirm=True)
    add("refresh-dialog", ["sold", "refresh", after("confirm", "__SecretShopOpenRefresh")],
        slide, interruptedOpen=True)
    add("last-confirm", refreshed, slide, ["openShop", "sold", "back", "home"], interruptedConfirm=True)
    add("fresh", [*refreshed, after("sold", "__SecretShopFresh")], scan, limit=2)
    add("exit", ["sold", "back"], "SceneRecoverDateChange", ["home"], limit=0)

    for item in ("Book", "Medal", "Points"):
        prefix = "" if item == "Book" else item.lower()
        top = [] if not prefix else [prefix + "Top"]
        offer, pay, sold = (prefix + x.title() if prefix else x for x in ("offer", "pay", "sold"))
        ready = [*top, offer]
        bought = [sold, "back", "home"] if not prefix else [sold, "home"]
        available = ["openShop", *ready, pay, *bought]
        gone = ["openShop", *top, *bought]
        key = item.lower()
        add(key + "-open", ready, purchase, available, item=item, purchases=1, limit=0)
        add(key + "-dialog", [*ready, after(pay, "__SecretShop" + item + "Buy")], purchase,
            available, item=item, purchases=1, limit=0)
        add(key + "-pay-sold", [*ready, pay], purchase, gone, item=item, limit=0)
        add(key + "-pay-available", [*ready, pay], purchase, available, item=item, purchases=1, limit=0)
        add(key + "-receipt", [*ready, pay, after(sold, "__SecretShopPurchased")], scan,
            gone, item=item, purchases=1, limit=0)
    for name, before in (("open-network", ["offer", "network"]), ("open-retry", ["offer", "retryOpenBook"]),
                         ("pay-network", ["offer", "pay", "network"]), ("pay-retry", ["offer", "pay", "retryPay"])):
        add("book-" + name, before, purchase, ["openShop", "offer", "pay", "sold", "back", "home"],
            purchases=1, limit=0)

    # Make the original 20-second opening deadline expire even on a fast host.
    # DateHomeEarly already shows the lobby star and menu. Delay before it appears.
    steps["slowDateBlack"] = {"image": steps["dateBlack"]["image"], "holdSeconds": 12}
    steps["slowDateNetwork"] = {"image": steps["diamond"]["image"], "holdSeconds": 21}
    for original in ("shop-date-book-open", "shop-date-refresh-open"):
        case = next(c for c in shop["cases"] if c["name"] == original)
        path = case["steps"].copy()
        index = path.index("dateBlack")
        path[index:index + 1] = ["slowDateBlack", "slowDateNetwork"]
        shop["cases"].append({**case, "name": original + "-slow", "steps": path})

    steps["redTop"] = {**steps["sold"], "image": "ShopRed.png"}
    steps["redStop"] = {"image": "ShopRed.png"}
    add("red-only", [after("redTop", "__SecretShopTopReady")], scan, ["openShop", "redStop"],
        book="No", red="Stop", redStop="__SecretShopStopRed", limit=0)
    # Next version: full return swipe needs a matching bottom with the same two overlapping rows.
    # Stop on the unmoved top immediately after the resumed swipe. This is a partial path.
    steps["redUnmoved"] = {"image": "ShopRed.png", "stopAfter": 1}
    add("red-marked", [after("redTop", "__SecretShopMarkRed")], scan,
        ["openShop", "redTop", "redUnmoved"], red="Stop", result="stop", limit=0)
