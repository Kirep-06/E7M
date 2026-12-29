package repeataction

import (
	"image/png"
	"os"
	"testing"
)

func TestReturnBody(t *testing.T) {
	read := func(name string) pageBody {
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
