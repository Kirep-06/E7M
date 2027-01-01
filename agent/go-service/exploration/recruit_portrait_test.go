package exploration

import (
	"image"
	"image/png"
	"os"
	"path/filepath"
	"testing"
)

func TestRecruitCopies(t *testing.T) {
	top, lower, right := box{499, 84, 135, 47}, box{499, 189, 135, 47}, box{812, 84, 135, 47}
	if firstCopy(nil) != (box{}) || firstCopy([]box{lower}) != lower ||
		firstCopy([]box{lower, right, top}) != top || firstCopy([]box{top, lower}) != top {
		t.Fatal("expected first eligible copy in screen order")
	}
	a := evidence{Box: top, Kind: "Ras", Role: 1}
	b := a
	b.Box = lower
	if a.sameForStep("PickHero", b) {
		t.Fatal("another row acquired the old click")
	}
	b = a
	b.Kind = "Arowell"
	if a.sameForStep("PickHero", b) {
		t.Fatal("another knight acquired the old click")
	}
	b = a
	b.Box[0] += 3
	if !a.sameForStep("PickHero", b) {
		t.Fatal("selection drift boundary rejected")
	}
	b.Box[0]++
	if a.sameForStep("PickHero", b) {
		t.Fatal("selection drift exceeded")
	}
}

func TestSelectedPortrait(t *testing.T) {
	if portraitROI(box{499, 84, 135, 47}) != (box{487, 72, 159, 71}) ||
		portraitROI(box{0, 0, 100, 46}) != (box{0, 0, 112, 58}) ||
		portraitROI(box{1180, 674, 100, 46}) != (box{1168, 662, 112, 58}) {
		t.Fatal("selected portrait search bounds")
	}
	f := frame{img: loadRecruitImage(t, "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/Clip48Hire.png")}
	hit := box{534, 88, 100, 46}
	for _, dx := range []int{-12, -4, -3, 0, 3, 4, 12} {
		choice := hit
		choice[0] += dx
		if (f.selectedCopy([]box{hit}, choice) == hit) != (abs(dx) <= 3) {
			t.Fatal("selected portrait displacement", dx)
		}
	}
	if f.selectedCopy(nil, hit) != (box{}) || f.selectedCopy([]box{{534, 193, 100, 46}}, hit) != (box{}) {
		t.Fatal("missing or different row authorized recruitment")
	}
}

func TestRecruitPortraitSequence(t *testing.T) {
	observe := func(x, button int) evidence {
		return evidence{Box: box{button, 642, 110, 37}, Kind: "Ras", Role: 1, Choices: []box{{x, 84, 135, 47}}}
	}
	for _, step := range []string{"Hire", "Fallback", "CostReturn"} {
		first := observe(496, 1036)
		c := candidate{first: &first, evidence: observe(499, 1038)}
		if _, stable := c.compare(step, observe(496, 1036)); !stable {
			t.Fatal(step, "boundary")
		}
		if _, stable := c.compare(step, observe(502, 1036)); stable {
			t.Fatal(step, "portrait drift")
		}
		if _, stable := c.compare(step, observe(496, 1039)); stable {
			t.Fatal(step, "button drift")
		}
	}
}

func TestRecruitSearch(t *testing.T) {
	for n := 0; n <= 25; n++ {
		s := journal{Swipes: n}
		if s.searching("ScrollForward") != (n < 8) || s.searching("ScrollBack") != (n >= 8 && n < 24) ||
			s.searching("Fallback") != (n == 24) || s.searching("PickHero") {
			t.Fatal("unexpected search step", n)
		}
		s.Choice = box{499, 84, 135, 47}
		if s.searching("ScrollForward") || s.searching("ScrollBack") || s.searching("Fallback") {
			t.Fatal("selection treated as a missing hero", n)
		}
	}
	for _, step := range []string{"ScrollForward", "ScrollBack", "Fallback"} {
		p := evidence{Kind: "Ras", Role: 1, Box: point(900, 335), Refs: []box{{690, 10, 90, 30}}, Picture: sample{70}}
		if step == "Fallback" {
			p = evidence{Kind: "Ras", Role: 1, Box: box{15, 5, 37, 42}}
		}
		c := candidate{evidence: p}
		next := journal{Swipes: 8}
		if c.cancelOnTransition(step, p, next, true, true) || c.first == nil {
			t.Fatal("missing second observation", step)
		}
		for _, test := range []struct {
			current      evidence
			valid, clear bool
		}{{evidence{}, true, true}, {p, true, false}, {p, false, true}} {
			changed := c
			changed.cancelOnTransition(step, test.current, next, test.valid, test.clear)
			if changed.Next != nil {
				t.Fatal("third sample lost, stale authorization retained", step)
			}
		}
		if c.cancelOnTransition(step, p, next, true, true) || c.Next == nil || c.Next.Swipes != 8 {
			t.Fatal("third observation must keep a single pending action", step)
		}
	}
}

func loadRecruitImage(t *testing.T, path string) image.Image {
	t.Helper()
	file, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	img, err := png.Decode(file)
	if err != nil {
		t.Fatal(err)
	}
	return img
}

func TestRecruitColors(t *testing.T) {
	load := func(path string) image.Image { return loadRecruitImage(t, path) }
	ref := func(id string) image.Image {
		return load("../../../assets/resource/image/DimensionalExploration/Hero" + id + ".png")
	}
	for id := range elements {
		img := ref(id)
		r := img.Bounds()
		b := box{0, 0, r.Dx(), r.Dy()}
		f := frame{img: img}
		if !f.portraitColor(b, img) {
			t.Fatal("original", id)
		}
		b[0]++
		if f.portraitColor(b, img) || !f.invalid {
			t.Fatal("clipped", id)
		}
	}
	for _, id := range []string{"Destina", "ShadowRose"} {
		img := ref(id + "0")
		r := img.Bounds()
		b := box{0, 0, r.Dx(), r.Dy()}
		// The English rose portrait is close to the base image (0.024).
		// The alternate Destina skin (0.230) requires its own template.
		f := frame{img: img}
		if !f.portraitColor(b, img) || f.portraitColor(b, ref(id)) != (id == "ShadowRose") || f.invalid {
			t.Fatal("variant", id)
		}
	}
	// USB recording 2026-12-31 10:05, before the tap and at recognition timeout.
	const dir = "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"
	top, lower := box{499, 84, 135, 47}, box{499, 189, 135, 47}
	before := frame{img: load(dir + "RasCopies.png")}
	after := frame{img: load(dir + "RasSelected.png")}
	both := []box{lower, top}
	if before.selectedCopy(both, top) != (box{}) || after.selectedCopy(both, top) != top ||
		after.selectedCopy(both, lower) != (box{}) || after.selectedCopy([]box{lower}, top) != (box{}) {
		t.Fatal("only the selected Ras row may authorize hire")
	}
	for id := range elements {
		portrait := ref(id)
		w, h := portrait.Bounds().Dx(), portrait.Bounds().Dy()
		// Align each real portrait at the same card's right edge.
		if after.portraitColor(box{634 - w, 84, w, h}, portrait) != (id == "Ras") || after.invalid {
			t.Fatal("wrong hero on highlighted Ras card", id)
		}
	}
	// Account frames stay outside the repository.
	if base := os.Getenv("E7M_D7_RECRUIT"); base != "" {
		top, lower := box{499, 84, 135, 47}, box{499, 189, 135, 47}
		both := []box{lower, top}
		before := frame{img: load(filepath.Join(base, "D7-3b8f3ab", "endstate.png"))}
		after := frame{img: load(filepath.Join(base, "alpha-837a136", "evidence", "042923-519284-9-__ExplorePickHero-1.png"))}
		ras := ref("Ras")
		for _, b := range both {
			if !before.portraitColor(b, ras) || before.selectedCopy(both, b) != (box{}) {
				t.Fatal("initial copies", b)
			}
		}
		if !after.portraitColor(top, ras) || after.selectedCopy(both, top) != top ||
			after.selectedCopy(both, lower) != (box{}) || after.selectedCopy([]box{lower}, top) != (box{}) {
			t.Fatal("only the clicked copy can authorize hire")
		}
	}
}
