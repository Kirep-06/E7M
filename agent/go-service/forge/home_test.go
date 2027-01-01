package forge

import (
	"bytes"
	"image/png"
	"os"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestBoxRecheck(t *testing.T) {
	s := memory{Count: 10, Stock: 15, Capacity: 20}
	a := &maa.CustomRecognitionArg{CustomRecognitionName: "ForgeBoxDue"}
	count := "9/20"
	text := func(string) string { return count }
	if s.boxDue(a, text) {
		t.Fatal("home estimate overrode box count")
	}
	a.CustomRecognitionName = "ForgeBelowThreshold"
	if !s.boxDue(a, text) || s.Stock != 9 || s.Capacity != 20 {
		t.Fatal("box count did not replace home estimate")
	}
	count = ""
	if s.boxDue(a, text) || s.Stock != 9 {
		t.Fatal("unreadable box treated as below threshold")
	}
}

func TestProgressAfterSale(t *testing.T) {
	raw, err := os.ReadFile("../../../tests/E7MTestset/ADB/Default/Forge/SaleEarly.png")
	if err != nil {
		t.Fatal(err)
	}
	img, err := png.Decode(bytes.NewReader(raw))
	if err != nil {
		t.Fatal(err)
	}
	s := memory{Verified: true, Gate: true, Capacity: 20, SaleStock: 20, SaleCapacity: 20}
	if !s.sold("0/20") || s.Last != -1 || s.Verified || s.Gate || s.Capacity != 0 {
		t.Fatal("sale did not reset home checks")
	}
	s.Stock, s.Capacity = 1, 20
	if !s.progress(img) || s.Last != 1 || s.progress(img) {
		t.Fatal("expected progress only on the first new frame after sale")
	}
	s.Stock++
	if !s.progress(img) || s.Last != 2 {
		t.Fatal("new stock did not advance production")
	}
}

func TestBelowThresholdReadOnly(t *testing.T) {
	before := memory{Count: 10, Stock: 15, Capacity: 200}
	a := &maa.CustomRecognitionArg{CustomRecognitionName: "ForgeBelowThreshold"}
	for count, want := range map[string]bool{
		"0/200": true, "9/200": true, "10/200": false, "200/200": false,
		"201/200": false, "0/0": false, "": false,
	} {
		s := before
		if got := s.boxDue(a, func(string) string { return count }); got != want || s != before {
			t.Errorf("count=%q got=%v changed=%v", count, got, s != before)
		}
	}
}

func TestSaleNeedsStockDrop(t *testing.T) {
	a := &maa.CustomRecognitionArg{CustomRecognitionName: "ForgeBoxDue"}
	for _, tc := range []struct {
		box, home string
		want      bool
	}{
		{"200/200", "0/200", true},
		{"200/200", "2/200", true},
		{"200/200", "200/200", false},
		{"100/100", "0/125", false},
		{"2/200", "1/200", true},
		{"2/200", "2/200", false},
		{"2/200", "3/200", false},
		{"2/200", "201/200", false},
		{"2/200", "", false},
	} {
		s := memory{Count: 1}
		if !s.boxDue(a, func(string) string { return tc.box }) {
			t.Fatalf("sale not registered for %s", tc.box)
		}
		s.FeverClicks, s.FeverMissing, s.FeverAt = 3, true, 12345
		pending := s
		if got := s.sold(tc.home); got != tc.want || !got && s != pending {
			t.Errorf("%s -> %q got=%v", tc.box, tc.home, got)
		}
		if tc.want && (s.FeverClicks != 0 || s.FeverMissing || s.FeverAt != pending.FeverAt) {
			t.Errorf("sale must reset FEVER attempts but keep the last click time for %q", tc.home)
		}
		s.FeverClicks = 1
		if tc.want && (s.sold(tc.home) || s.FeverClicks != 1) {
			t.Errorf("same sale credited twice for %q", tc.home)
		}
	}
}

func TestChallengeVerification(t *testing.T) {
	s := memory{Verified: true}
	arrow := func(string) string { return "ForgeUpgradeArrow" }
	if s.challengeCheck("ForgeCanChallenge", arrow) || s.Verified {
		t.Fatal("blocked challenge retained verification")
	}
	s.Verified = true
	s.challengeCheck("ForgeLost", nil)
	if s.challengeCheck("ForgeCanChallenge", nil) || s.Verified || !s.Lost {
		t.Fatal("lost challenge was not blocked")
	}
}
