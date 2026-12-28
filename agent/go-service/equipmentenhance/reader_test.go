package equipmentenhance

import (
	"image"
	"image/png"
	"os"
	"testing"

	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func equipmentFrame(t *testing.T, name string) frame {
	t.Helper()
	file, err := os.Open("../../../tests/E7MTestset/ADB/Default/EquipmentEnhance/" + name + ".png")
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	img, err := png.Decode(file)
	if err != nil {
		t.Fatal(err)
	}
	return frame{img: img}
}

func TestSelectionBoxFromCardEdge(t *testing.T) {
	for _, tc := range []struct {
		name string
		y    int
	}{
		{"GrayBag", 153}, {"Rare", 153}, {"Shift", 153},
		{"Locked88", 171}, {"Locked88", 299},
		{"Locked88Partial", 223}, {"Locked88Partial", 352}, {"Locked88Partial", 480},
	} {
		f := equipmentFrame(t, tc.name)
		for _, x := range []int{144, 315, 486, 657} {
			// 只改变列估计，原图及真实边缘不动。固定列加偏移无法通过。
			for _, offset := range []int{0, -4, -3, 3, 4} {
				got, ok := f.selectionBox(maa.Rect{x + offset, tc.y, 165, 111})
				if !ok || got != (maa.Rect{x + 27, tc.y + 24, 42, 42}) {
					t.Errorf("%s column %d offset %d: %v", tc.name, x, offset, got)
				}
				// 只核位置分档的边界，不把估计框当作实拍帧。
				estimate := maa.Rect{x + offset + 27, tc.y + 24, 42, 42}
				if recogtarget.WithinDrift(inputRisk("EquipmentSelect"), estimate, got) != (offset >= -3 && offset <= 3) {
					t.Errorf("unexpected selection tolerance for offset %d", offset)
				}
			}
		}
	}
	for _, name := range []string{"EmptyBag", "GrayPanel"} {
		f := equipmentFrame(t, name)
		if _, ok := f.selectionBox(maa.Rect{486, 153, 165, 111}); ok {
			t.Errorf("%s: accepted without a card", name)
		}
	}
}

func TestStageCache(t *testing.T) {
	f := equipmentFrame(t, "HeroReturn")
	roi := image.Rect(96, 85, 136, 103)
	mask := f.scan(badge, roi, nil)
	slot := textRead{mask: &mask, value: "+6"}
	if f.stage(&slot) != 6 {
		t.Fatal("unchanged badge missed")
	}
	if mask.matches(equipmentFrame(t, "Stable").scan(badge, roi, nil)) ||
		mask.matches(f.scan(white, roi, nil)) || mask.matches(f.scan(badge, roi.Add(image.Pt(1, 0)), nil)) {
		t.Fatal("different stage, color or ROI reused")
	}
	if equipmentFrame(t, "HeroPanel").stage(&slot) != 0 || slot != (textRead{}) {
		t.Fatal("absent badge retained previous level")
	}
}

func TestPreviewMatches(t *testing.T) {
	for _, tc := range []struct {
		stage, target int
		label         string
		want          bool
	}{
		{0, 3, "+3", true}, {4, 6, "+2", true}, {6, 9, "+3", true}, {14, 15, "+1", true},
		{0, 3, "+6", false}, {4, 6, "+3", false}, {6, 9, "+9", false}, {0, 6, "+6", false},
		{6, 9, "", false}, {6, 9, "?", false}, {6, 9, "-3", false}, {15, 18, "+3", false},
	} {
		if previewMatches(tc.stage, tc.target, tc.label) != tc.want {
			t.Errorf("unexpected preview decision: %+v", tc)
		}
	}
}

func TestEquipmentEvidence(t *testing.T) {
	base := equipmentFrame(t, "Base").header()
	if similar(equipmentFrame(t, "Max").header(), equipmentFrame(t, "PowderRefund").header(), .96) {
		t.Fatal("unrelated level 88 shoes accepted for powder refund")
	}
	for _, name := range []string{"Preview", "Menu", "Max"} {
		if similar(base, equipmentFrame(t, name).header(), .96) {
			t.Fatalf("different item accepted: %s", name)
		}
	}
	for _, pair := range [][2]string{{"HeroReturn", "HeroPreview"}, {"Menu", "Second"}, {"Legend", "Preview"}, {"PowderRefund", "PowderMax"}} {
		a, b := equipmentFrame(t, pair[0]), equipmentFrame(t, pair[1])
		if !similar(a.header(), b.header(), .96) {
			t.Errorf("same item rejected: %v", pair)
		}
	}
	for _, name := range []string{"Preview", "HeroPreview", "Second"} {
		f := equipmentFrame(t, name)
		c := candidate{header: f.header(), values: f.materialFields()}
		if !sameCandidate(c, c) {
			t.Errorf("missing material or cost: %s", name)
		}
	}
	a := candidate{header: base, values: equipmentFrame(t, "Preview").materialFields()}
	b := candidate{header: base, values: equipmentFrame(t, "Second").materialFields()}
	if sameCandidate(a, b) {
		t.Fatal("changed preview was treated as the same transaction")
	}
}

func TestBagToPanelIdentity(t *testing.T) {
	for _, pair := range [][2]string{
		{"Rare", "Base"}, {"Bag", "Legend"}, {"HeroBag", "HeroPanel"},
		{"GrayBag", "GrayPanel"}, {"GrayNextBag", "GrayNextPanel"},
		{"Locked85", "Locked85Panel"}, {"Locked88", "Locked88Panel"},
	} {
		a, b := equipmentFrame(t, pair[0]), equipmentFrame(t, pair[1])
		if !similar(a.icon(895, 187, 60), b.icon(51, 105, 66), .86) {
			t.Errorf("icon mismatch: %v", pair)
		}
	}
	id := itemIdentity{level: 88, icon: equipmentFrame(t, "Locked88").icon(895, 187, 60),
		values: []stat{{Value: 25}, {Value: 14, Percent: true}, {Value: 14, Percent: true}}}
	icon := equipmentFrame(t, "Locked88Panel").icon(51, 105, 66)
	if !id.matches(icon, 88, id.values) || id.matches(icon, 85, id.values) ||
		id.matches(icon, 88, id.values[:2]) || id.matches(equipmentFrame(t, "Base").icon(51, 105, 66), 88, id.values) {
		t.Fatal("missing, changed, or mismatched identity")
	}
	other := append([]stat(nil), id.values...)
	other[1].Value++
	if id.matches(icon, 88, other) {
		t.Fatal("same icon with a changed stat")
	}
}

func TestSubMasks(t *testing.T) {
	roi := image.Rect(38, 300, 197, 324)
	preview := equipmentFrame(t, "HeroPreview")
	roll := newMask(orange, roi)
	name := preview.scan(white, roi, &roll)
	if !name.matches(preview.scan(white, roi, nil)) || !roll.matches(preview.scan(orange, roi, nil)) || roll.bounds.Empty() {
		t.Fatal("combined scan changed the name or roll")
	}
	gray := newMask(orange, roi)
	reentered := equipmentFrame(t, "HeroReturn").scan(white, roi, &gray)
	if name.matches(reentered) || gray.bounds.Dy() >= 6 {
		t.Fatal("inline gray roll must be read with the name")
	}
}

func TestSubLayout(t *testing.T) {
	for _, tc := range []struct {
		quality             string
		stage, count, rolls int
	}{
		{"稀有", 8, 2, 2}, {"稀有", 9, 3, 2}, {"稀有", 12, 4, 2},
		{"英雄", 9, 3, 3}, {"英雄", 12, 4, 3}, {"传说", 4, 4, 1},
	} {
		e := equipment{Quality: tc.quality, Enhance: tc.stage}
		if n, rolls := e.subLayout(); n != tc.count || rolls != tc.rolls {
			t.Fatalf("%s +%d: %d stats, %d rolls", tc.quality, tc.stage, n, rolls)
		}
	}
}
