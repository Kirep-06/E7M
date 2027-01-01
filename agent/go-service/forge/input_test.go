package forge

import (
	"encoding/json"
	"image"
	"image/png"
	"os"
	"path/filepath"
	"testing"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestInputPlans(t *testing.T) {
	raw, err := os.ReadFile("../../../assets/resource/pipeline/ArtenaForge/Flow.json")
	if err != nil {
		t.Fatal(err)
	}
	var flow map[string]struct {
		Action       string
		CustomAction string            `json:"custom_action"`
		Recognition  string            `json:"custom_recognition"`
		Sources      []json.RawMessage `json:"all_of"`
		Param        struct {
			Risk string `json:"position_risk"`
		} `json:"custom_action_param"`
	}
	if err = json.Unmarshal(raw, &flow); err != nil {
		t.Fatal(err)
	}
	normal, irreversible := 0, 0
	for name, n := range flow {
		var risk recogtarget.Risk
		var want string
		repeat := n.CustomAction == "RepeatUntilFoundAction" || n.CustomAction == "RepeatUntilNotFoundAction"
		if n.Action != "Click" && !repeat {
			continue
		}
		if (name == "__ForgeClaim" || name == "__ForgeFever") != (n.Action == "Click") {
			t.Errorf("%s unexpected input route", name)
		}
		switch name {
		case "__ForgeClaim", "__ForgeSell", "__ForgeFever", "__ForgeUpgrade", "__ForgeStartBattle", "__ForgeWin", "__ForgeLoss":
			irreversible++
			risk, want = recogtarget.RiskIrreversible, "irreversible"
		default:
			normal++
			risk, want = recogtarget.RiskNormal, "normal"
		}
		if repeat && n.Param.Risk != want {
			t.Errorf("%s changed retry risk", name)
		}
		if op, ok := actions[name]; ok {
			if n.Recognition != "ForgeInput" || op.risk != risk {
				t.Errorf("%s bypasses business check", name)
			}
		} else if n.Recognition != "" || len(n.Sources) != 1 || string(n.Sources[0]) != `"`+name+`Source"` {
			t.Errorf("%s missing native source", name)
		}
	}
	if normal != 8 || irreversible != 7 {
		t.Fatalf("unexpected action counts %d/%d", normal, irreversible)
	}
}

func TestSaleReadyOnce(t *testing.T) {
	img := forgeImage(t, "Storage")
	arg := &maa.CustomRecognitionArg{Img: img, Roi: maa.Rect{600, 610, 65, 24}}
	offer := actions["__ForgeSell"]
	noCount := func(name string) string { t.Fatalf("unnecessary quantity check %s", name); return "" }
	if _, ok := offer.evaluate(arg, memory{}, noCount); ok {
		t.Fatal("button alone authorized sale")
	}
	base := memory{Count: 25}
	reads := 0
	home, ok := actions["__ForgeOpenBox"].evaluate(&maa.CustomRecognitionArg{Img: forgeImage(t, "Full")}, base, func(node string) string {
		if node != "ForgeStock" {
			t.Fatal(node)
		}
		reads++
		return "26/200"
	})
	if !ok || reads != 1 || !home.state.SaleReady || base.SaleReady {
		t.Fatal("threshold should qualify once")
	}
	full, ok := actions["__ForgeOpenFull"].evaluate(arg, memory{Count: 999}, noCount)
	if !ok || !full.state.SaleReady {
		t.Fatal("full mark alone should qualify")
	}
	for _, start := range []memory{home.state, full.state} {
		if !start.retryCheck("ForgeSaleReady", nil, noCount) || start.boxDue(&maa.CustomRecognitionArg{CustomRecognitionName: "ForgeBelowThreshold"}, noCount) {
			t.Fatal("a second threshold check can override the current batch")
		}
		a, first := offer.evaluate(arg, start, noCount)
		b, second := offer.evaluate(arg, start, noCount)
		if !first || !second || !sameProposal(a, b) || a.state != start {
			t.Fatal("sell must recheck only the actual panel and button before taking the receipt baseline")
		}
		// 售前两页数量、容量不同，甚至箱内低于阈值，均不撤销资格。
		b.state.submitSale("13/125")
		if b.state.SaleReady || b.state.SaleStock != 13 || b.state.SaleCapacity != 125 {
			t.Fatal("incorrect receipt baseline")
		}
		if _, again := offer.evaluate(arg, b.state, noCount); again {
			t.Fatal("pending sale repeated")
		}
		if b.state.sold("13/125") || b.state.sold("0/200") || !b.state.sold("2/125") || b.state.sold("1/125") {
			t.Fatal("wrong post-sale result")
		}
	}
	home.state.submitSale("")
	full.state.submitSale("")
	if !home.state.sold("0/200") || full.state.sold("0/200") || full.state.SaleReady {
		t.Fatal("a missing baseline cannot authorize repeat sale or assume success")
	}
	if !sellEnabled(forgeImage(t, "Storage200")) || sellEnabled(forgeImage(t, "Full")) {
		t.Fatal("sell button background")
	}
}

func forgeImage(t *testing.T, name string) image.Image {
	t.Helper()
	f, err := os.Open("../../../tests/E7MTestset/ADB/Default/Forge/" + name + ".png")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	img, err := png.Decode(f)
	if err != nil {
		t.Fatal(err)
	}
	return img
}

func TestClaimAnchor(t *testing.T) {
	target := maa.Rect{1000, 90, 38, 28}
	for name, want := range map[string]bool{"Full": true, "SaleUpdated": true, "Lobby": false, "Storage": false} {
		box, ok := questAnchor(forgeImage(t, name), target)
		if ok != want || box == target {
			t.Errorf("%s anchor %v hit %v", name, box, ok)
		}
	}
}

func TestBattleButtons(t *testing.T) {
	for _, tc := range []struct {
		image, node  string
		region, want maa.Rect
	}{
		{"ReadyChallenge", "__ForgeStartBattle", maa.Rect{582, 607, 115, 48}, maa.Rect{617, 620, 47, 23}},
		{"Victory", "__ForgeWin", maa.Rect{597, 492, 87, 49}, maa.Rect{617, 504, 47, 23}},
	} {
		img := forgeImage(t, tc.image)
		op := actions[tc.node]
		p, ok := op.evaluate(&maa.CustomRecognitionArg{Img: img, Roi: tc.region}, memory{}, nil)
		if !ok || p.anchor != tc.want || p.target != p.anchor {
			t.Fatalf("%s got %+v", tc.node, p.anchor)
		}
		if _, ok := returnArrow(img); ok {
			t.Fatalf("%s mistaken for return", tc.image)
		}
		for _, delta := range []int{-3, -2, 2, 3} {
			next := p.anchor
			next[0] += delta
			next[1] -= delta
			if recogtarget.WithinDrift(op.risk, p.anchor, next) != (delta >= -2 && delta <= 2) {
				t.Errorf("%s delta %d", tc.node, delta)
			}
		}
	}
	fade, ok := buttonLabel(forgeImage(t, "VictoryFade"), maa.Rect{597, 492, 87, 49})
	if !ok || !recogtarget.WithinDrift(recogtarget.RiskIrreversible, fade, maa.Rect{617, 504, 47, 23}) {
		t.Errorf("in-range glyph size rejected: %v", fade)
	}
}

func TestClaimAndGateIdentity(t *testing.T) {
	before := memory{Verified: true}
	arg := &maa.CustomRecognitionArg{Img: forgeImage(t, "Full"), Roi: maa.Rect{998, 64, 233, 3}}
	claim := func(id, count string) (proposal, bool) {
		return actions["__ForgeClaim"].evaluate(arg, before, func(k string) string {
			if k == "ForgeQuestCount" {
				return count
			}
			return id
		})
	}
	first, ok := claim("任务 12", "8/8")
	other, _ := claim("任务 13", "8/8")
	change, _ := claim("任务 12", "9/9")
	_, partial := claim("任务 12", "7/8")
	if !ok || first.target != (maa.Rect{1000, 90, 38, 28}) || partial || sameProposal(first, other) || sameProposal(first, change) || before.Quest != "" {
		t.Fatal("claim must bind both the completed task and its count")
	}
	gate := actions["__ForgeOpenGate"]
	a, ok := gate.evaluate(arg, before, func(string) string { return "" })
	_, blocked := gate.evaluate(arg, before, func(string) string { return "arrow" })
	b, again := gate.evaluate(arg, before, func(string) string { return "" })
	if !ok || !again || blocked || !sameProposal(a, b) || !before.Verified || a.state.Verified {
		t.Fatal("gate snapshots consumed the live qualification")
	}
}

func TestSkillPlateColors(t *testing.T) {
	img := forgeImage(t, "Skills")
	for col := 0; col < 5; col++ {
		x := 89 + col*pitch
		enabled, known := button(img, x)
		if !known || enabled != (col < 2) {
			t.Errorf("card %d: enabled=%t known=%t", col+1, enabled, known)
		}
	}
	// 卡片间的空白不能当作锁定或可升级按钮。
	if _, known := button(img, 89+pitch/2); known {
		t.Fatal("classified gap between cards")
	}
}

func TestSamePanelForRetry(t *testing.T) {
	img := forgeImage(t, "Skills")
	orig := inspect(img)
	if orig.Target != 89 || orig.Count == 0 {
		t.Fatal("expected the original upgrade target")
	}
	current := memory{Stable: orig}
	if !current.retryCheck("ForgeSamePanel", img, nil) {
		t.Fatal("unchanged panel lost")
	}
	for _, variant := range []string{"title", "price", "replacement", "missing"} {
		changed := orig
		switch variant {
		case "title":
			changed.Titles[0]++
		case "price":
			changed.Price++
		case "replacement":
			changed.Target += pitch
		case "missing":
			changed.Target = 0
		}
		if changed.sameCards(orig) {
			t.Errorf("accepted %s", variant)
		}
	}
	box, found := current.cardCheck("ForgeUpgradeTarget", img, maa.Rect{})
	if !found || box != (maa.Rect{64, 612, 50, 33}) {
		t.Fatalf("unexpected price band %v", box)
	}
	match := func(dx, dy, dh int) bool {
		prev := orig
		prev.First += dx
		prev.Target += dx
		prev.PriceTop += dy
		prev.PriceHeight += dh
		p, ok := actions["__ForgeUpgrade"].evaluate(&maa.CustomRecognitionArg{Img: img, Roi: box}, memory{Stable: prev}, nil)
		if ok && (p.anchor != box || p.target != (maa.Rect{64, 620, 50, 16})) {
			t.Fatalf("unexpected upgrade anchor %v or click %v", p.anchor, p.target)
		}
		return ok
	}
	if !match(0, 0, 0) || !match(2, -2, 0) || !match(-2, 2, 0) ||
		match(3, 0, 0) || match(-3, 0, 0) || match(0, 3, 0) || match(0, -3, 0) || match(0, 0, 1) {
		t.Fatal("upgrade exceeded risk bound")
	}
	same := actions["__ForgeUpgrade"].compare(current)
	for _, axis := range []int{0, 1} {
		for _, step := range []int{-1, 1} {
			first, last := proposal{state: current, anchor: box}, proposal{state: current, anchor: box}
			first.anchor[axis] += step
			last.anchor[axis] += 2 * step
			if same(first, last) || !same(last, last) {
				t.Fatalf("moving or settled price band misclassified: axis %d step %d", axis, step)
			}
		}
	}
}

func TestRetryEvidence(t *testing.T) {
	s := memory{Stock: 25, Capacity: 200, Count: 25, NewSeen: true}
	for _, hint := range []string{"ForgeUpgradeNew", "ForgeGate", "ForgeUpgradeArrow", ""} {
		got := s.retryCheck("ForgeSameHints", nil, func(node string) string {
			if node == hint {
				return node
			}
			return ""
		})
		if got != (hint == "ForgeUpgradeNew") {
			t.Errorf("hint %q confused with the original", hint)
		}
	}
}

// 同一任务的检查、升级和回执原帧只留在本机。跨页后不能把旧价签当作新一轮升级依据。
func TestUpgradeFrames(t *testing.T) {
	root := os.Getenv("E7M_FORGE_RAW")
	if root == "" {
		t.Skip("set E7M_FORGE_RAW to forge/raw")
	}
	load := func(name string) image.Image {
		t.Helper()
		f, err := os.Open(filepath.Join(root, name+".png"))
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		img, err := png.Decode(f)
		if err != nil {
			t.Fatal(err)
		}
		return img
	}
	for _, frames := range [][3]string{
		{"20261225-075623-E7M-linear-forge-ForgeInspect-92964653BCCE1CA9", "20261225-075624-E7M-linear-forge-ForgeUpgrade-3752784292EB97B3", "20261225-075627-E7M-linear-forge-ForgeAdvanced-20115642C53C1BA0"},
		{"20261225-080743-E7M-linear-forge-ForgeInspect-EEE5522EB32ACF0B", "20261225-080743-E7M-linear-forge-ForgeUpgrade-B95B65F8D306C28D", "20261225-080745-E7M-linear-forge-ForgeAdvanced-BC967AEADB5A9B04"},
	} {
		t.Run(frames[1], func(t *testing.T) {
			before, button, after := load(frames[0]), load(frames[1]), load(frames[2])
			var state memory
			state.cardCheck("ForgeStableCards", before, maa.Rect{})
			if _, ok := state.cardCheck("ForgeStableCards", before, maa.Rect{}); !ok {
				t.Fatal("unstable original panel")
			}
			band, ok := state.cardCheck("ForgeUpgradeTarget", button, maa.Rect{})
			if !ok {
				t.Fatal("missing price band")
			}
			op := actions["__ForgeUpgrade"]
			proposal, ok := op.evaluate(&maa.CustomRecognitionArg{Img: button, Roi: band}, state, nil)
			if !ok || proposal.anchor != band || proposal.target != (maa.Rect{band[0], band[1] + band[3]/2 - 8, 50, 16}) {
				t.Fatalf("target mismatch %v %v", state.Stable, inspect(button))
			}
			state = proposal.state
			for _, img := range []image.Image{button, button, after} {
				if _, ok := state.cardCheck("ForgeAdvanced", img, maa.Rect{}); ok {
					t.Fatal("premature upgrade receipt")
				}
			}
			for _, node := range []string{"SceneWaitNetworkExit", "SceneHandleCommonPopup", "ForgeCloseLevel"} {
				resumed := state
				hits := func(name string) (uint64, error) {
					if name == node {
						return 1, nil
					}
					return 0, nil
				}
				for i := 1; i <= 2; i++ {
					if !resumed.resumeUpgrade(hits) {
						t.Fatal("cannot read interruption")
					}
					if _, ok := resumed.cardCheck("ForgeAdvanced", after, maa.Rect{}); ok != (i == 2) {
						t.Fatalf("%s receipt frame %d", node, i)
					}
				}
			}
			if _, ok := state.cardCheck("ForgeAdvanced", after, maa.Rect{}); !ok {
				t.Fatal("missing confirmed upgrade")
			}
			if _, ok := op.evaluate(&maa.CustomRecognitionArg{Img: button, Roi: band}, state, nil); ok {
				t.Fatal("old upgrade accepted after receipt")
			}
		})
	}
}

func TestQuestIntervalAndReceipt(t *testing.T) {
	s := memory{}
	if !s.questDue(1) {
		t.Fatal("first check should be immediate")
	}
	s.QuestAt = 1000
	if s.questDue(30999) || !s.questDue(31000) {
		t.Fatal("expected 30 second interval")
	}
	check := func(name, id, count string) bool {
		_, hit := s.questCheck(name, maa.Rect{}, func(key string) string {
			if key == "ForgeQuestCount" {
				return count
			}
			return id
		})
		return hit
	}
	for _, count := range []string{"", "0/0", "1/10", "2/1"} {
		if check("ForgeClaimable", "", count) {
			t.Fatalf("invalid progress %q", count)
		}
	}
	for n := 1; n <= 3; n++ {
		if !check("ForgeClaimable", "", "2/2") || s.QuestClicks != n {
			t.Fatalf("missing number blocked click %d", n)
		}
	}
	if check("ForgeClaimable", "任务36", "2/2") || s.Quest != "36" || check("ForgeClaimed", "任务36", "2/2") {
		t.Fatal("same reward must keep its click count")
	}
	if !check("ForgeClaimable", "任务37", "2/2") || s.QuestClicks != 1 {
		t.Fatal("new task with same total")
	}
	if !check("ForgeClaimed", "", "0/2") || s.QuestClicks != 0 {
		t.Fatal("progress alone should confirm")
	}
	if !check("ForgeClaimable", "任务38", "1/1") || !check("ForgeClaimed", "任务39", "") {
		t.Fatal("number alone should confirm")
	}
}
