package secretshop

import (
	"image/png"
	"os"
	"path/filepath"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestMissedGoldIcon(t *testing.T) {
	icon := &maa.RecognitionDetail{Name: "icon", Algorithm: "TemplateMatch", Results: &maa.RecognitionResults{}}
	d := &maa.RecognitionDetail{Name: "CommonGoldAmount", Algorithm: "And", CombinedResult: []*maa.RecognitionDetail{icon}}
	if !missedGoldIcon(d) {
		t.Fatal("expected icon miss")
	}
	d.Hit = true
	if missedGoldIcon(d) {
		t.Fatal("must keep the original result")
	}
	d.Hit = false
	d.CombinedResult = append(d.CombinedResult, &maa.RecognitionDetail{Algorithm: "Custom"})
	if missedGoldIcon(d) {
		t.Fatal("amount failure is not an icon miss")
	}
	d.CombinedResult = d.CombinedResult[:1]
	icon.Results = nil
	if missedGoldIcon(d) {
		t.Fatal("missing evidence")
	}
}

func TestShopGoldBounds(t *testing.T) {
	sky := maa.Rect{888, 17, 18, 32}
	gold := maa.Rect{731, 20, 27, 26}
	roi, ok := goldTextROI(gold, sky)
	if !ok || roi != (maa.Rect{760, 25, 122, 17}) {
		t.Fatal(roi)
	}
	if _, ok := goldTextROI(maa.Rect{701, 34, 24, 12}, sky); ok {
		t.Fatal("V2403A decoration before the gold icon")
	}
	for _, wrong := range []maa.Rect{{}, {707, 17, 18, 32}, {768, 17, 18, 32}, {1090, 17, 18, 32}} {
		if _, ok := goldTextROI(gold, wrong); ok {
			t.Fatal(wrong)
		}
	}
	// 使用真实八位和六位顶栏，缩窄框后即使间距仍在范围内，也要拦截残留笔画。
	for _, sample := range []struct {
		name         string
		left         int
		text, digits maa.Rect
	}{
		{"Long", 760, maa.Rect{763, 26, 105, 16}, maa.Rect{763, 25, 105, 17}},
		{"Short", 789, maa.Rect{793, 26, 75, 16}, maa.Rect{792, 25, 76, 17}},
	} {
		path := filepath.Join("..", "..", "..", "tests", "E7MTestset", "ADB", "Default", "Currency", sample.name+".png")
		f, err := os.Open(path)
		if err != nil {
			t.Fatal(err)
		}
		img, decodeErr := png.Decode(f)
		closeErr := f.Close()
		if decodeErr != nil {
			t.Fatal(decodeErr)
		}
		if closeErr != nil {
			t.Fatal(closeErr)
		}
		r := maa.Rect{sample.left, 25, 882 - sample.left, 17}
		if !wholeGold(img, r, sample.text, sample.digits) {
			t.Fatal(sample.name)
		}
		for _, cut := range []maa.Rect{
			{sample.digits[0] + 2, 25, sample.digits[2] - 2, 17},
			{sample.digits[0], 25, sample.digits[2] - 2, 17},
			{915, 25, 35, 17},
		} {
			if wholeGold(img, r, sample.text, cut) {
				t.Fatalf("%s accepted clipped or adjacent amount %v", sample.name, cut)
			}
		}
	}
}
