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

func TestFeverAfterSale(t *testing.T) {
	raw, err := os.ReadFile("../../../tests/E7MTestset/ADB/Default/Forge/SaleEarly.png")
	if err != nil {
		t.Fatal(err)
	}
	img, err := png.Decode(bytes.NewReader(raw))
	if err != nil {
		t.Fatal(err)
	}
	s := memory{FeverDim: true, Verified: true, Gate: true, Capacity: 20}
	if _, ok := s.check(nil, &maa.CustomRecognitionArg{CustomRecognitionName: "ForgeSold"}); !ok || s.FeverDim || s.Verified || s.Gate || s.Capacity != 0 {
		t.Fatal("sale did not reset home checks")
	}
	reads := 0
	dim := func(string) string { reads++; return "ForgeFeverDim" }
	s.Stock, s.Capacity = 1, 20
	if !s.progress(img, dim) || !s.AfterSale || reads != 0 || s.Last != 1 {
		t.Fatal("first frame after sale used stale FEVER state")
	}
	s.Stock++
	if !s.progress(img, dim) || s.AfterSale || !s.FeverDim || reads != 1 {
		t.Fatal("production did not resume FEVER checks")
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
