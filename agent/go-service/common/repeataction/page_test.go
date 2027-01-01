package repeataction

import (
	"image/png"
	"os"
	"testing"
)

func readPageBody(t *testing.T, name string) pageBody {
	t.Helper()
	f, err := os.Open("../../../../tests/E7MTestset/ADB/Default/" + name + ".png")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	img, err := png.Decode(f)
	if err != nil {
		t.Fatal(err)
	}
	return sampleBody(img)
}

func TestLoginSignInIdentity(t *testing.T) {
	meru := readPageBody(t, "Scene/Meru")
	novice := readPageBody(t, "Scene/Novice")
	u := inputUsage{Sent: map[string]int{}}
	a := u.signInIdentity(signInPage{Body: meru})
	u.Sent[a] = 3
	b := u.signInIdentity(signInPage{Body: novice})
	u.Sent[b] = 1
	if a == "" || b == "" || a == b || u.Sent[u.signInIdentity(signInPage{Body: meru})] != 3 {
		t.Fatal("consecutive sign-ins must retain independent budgets across reentry")
	}
	if u.signInIdentity(signInPage{Body: nil}) != "" || len(u.SignIns) != 2 {
		t.Fatal("missing evidence created a new sign-in")
	}
	if id := u.signInIdentity(signInPage{Body: readPageBody(t, "Scene/NoviceLevelLocked")}); id != "" && id != b {
		t.Fatal("reward state change created a new sign-in")
	}
}

func TestSignInTitleAndReentry(t *testing.T) {
	// 已确认同一标题时，奖励区域变化不能丢失补点机会或重新取得次数。
	meru := signInPage{Title: "__ScenePrivateMeruSignIn", Body: readPageBody(t, "Scene/Meru")}
	achievement := signInPage{Title: meru.Title, Body: readPageBody(t, "../CN/Scene/MeruAchievement")}
	returning := signInPage{Title: "__ScenePrivateReturnSignIn", Body: readPageBody(t, "../CN/Scene/ReturnSignIn")}
	usage := inputUsage{Sent: map[string]int{}}
	id := usage.signInIdentity(meru)
	usage.Sent[id] = 4
	if id == "" || usage.signInIdentity(achievement) != id || meru.changed(achievement) {
		t.Fatal("same sign-in lost its budget")
	}
	if next := usage.signInIdentity(returning); next == "" || next == id || !achievement.changed(returning) {
		t.Fatal("return event needs its own sign-in")
	}
}

func TestReturnBody(t *testing.T) {
	read := func(name string) pageBody {
		return readPageBody(t, name)
	}
	a, b := read("ShopEnergy/ExchangeSold"), read("ShopEnergy/GeneralSold")
	if !a.stable(a) || !a.changed(b) {
		t.Fatal("different store panels not distinguished")
	}
	for _, pair := range [][2]string{{"ShopEnergy/Exchange", "ShopEnergy/ExchangeSold"}, {"ShopEnergy/General", "ShopEnergy/GeneralSold"}, {"ShopEnergy/GridGeneral", "ShopEnergy/GridGeneralShift"}, {"ShopEnergy/GridExchange", "ShopEnergy/GridExchangeShift"}} {
		if read(pair[0]).changed(read(pair[1])) {
			t.Error("same store panel acquired new budget", pair)
		}
	}
	for _, label := range []string{"", "Store"} {
		u := inputUsage{Sent: map[string]int{"": 3}, Layer: label, Body: a}
		u.enterPage("", a)
		u.enterPage(label, nil)
		if u.Sent[""] != 3 {
			t.Fatal("title flicker")
		}
		u.enterPage(label, b)
		if u.Sent[""] != 0 {
			t.Fatal("new layer")
		}
	}
}
