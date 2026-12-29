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
	a := u.signInIdentity(meru)
	u.Sent[a] = 3
	b := u.signInIdentity(novice)
	u.Sent[b] = 1
	if a == "" || b == "" || a == b || u.Sent[u.signInIdentity(meru)] != 3 {
		t.Fatal("consecutive sign-ins must retain independent budgets across reentry")
	}
	if u.signInIdentity(nil) != "" || len(u.SignIns) != 2 {
		t.Fatal("missing evidence created a new sign-in")
	}
	if id := u.signInIdentity(readPageBody(t, "Scene/NoviceLevelLocked")); id != "" && id != b {
		t.Fatal("reward state change created a new sign-in")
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
