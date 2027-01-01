package episode

import (
	"image"
	"image/color"
	"image/png"
	"os"
	"testing"
)

func TestAutoArrowSequence(t *testing.T) {
	frame := func(c color.RGBA) image.Image {
		img := image.NewRGBA(image.Rect(1108, 12, 1150, 54))
		img.SetRGBA(1110, 14, c)
		return img
	}
	mixed := frame(color.RGBA{230, 210, 210, 255})
	white := frame(color.RGBA{255, 255, 255, 255})
	dark := frame(color.RGBA{0, 0, 0, 255})
	for _, tc := range []struct {
		first, second, third image.Image
		want                 bool
	}{
		{mixed, white, dark, false}, {white, mixed, dark, false}, {white, white, white, true},
	} {
		same := arrowSequence()
		if !same(tc.first, tc.second) || same(tc.first, tc.third) != tc.want {
			t.Fatal("expected both adjacent and first-sample arrow comparisons")
		}
	}
}

func TestAutoRetryFrames(t *testing.T) {
	frame := func(name string) image.Image {
		t.Helper()
		f, err := os.Open("../../../tests/E7MTestset/ADB/Default/" + name + ".png")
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
	idle := autoArrow(frame("Arena/Skill"))
	if idle == (arrowMask{}) || idle == autoArrow(frame("EpisodePush/StarterAuto")) {
		t.Fatal("自动战斗启动后不得继续按静止箭头补点")
	}
}

func TestReturnRequiresCurrentSuccessor(t *testing.T) {
	old := receipts{Wins: 1, Stories: 2, Reentries: 1}
	battle := progress{Kind: fightStage, Before: old}
	story := progress{Kind: storyStage, Before: old}
	won, observed := old, old
	won.Wins++
	observed.Stories++
	if battle.canFinish(won) || story.canFinish(won) || story.canFinish(old) {
		t.Fatal("列表或其他操作的后继不能确认当前请求")
	}
	battle.Submission = submission{Node: startNode, Deadline: 123, Successor: "__EpisodeProgressVisible"}
	if battle.canFinish(old) || battle.canFinish(observed) || !battle.canFinish(won) || !story.canFinish(observed) {
		t.Fatal("战斗与剧情须各自走本次正常后继")
	}
	observed.Reentries++
	if story.canFinish(observed) || battle.resetView() != battle || story.resetView() != story {
		t.Fatal("日切不可将中断的剧情视作结束或清除已发操作")
	}
}

func TestIconBand(t *testing.T) {
	for _, name := range []string{"Cleared", "Locked", "Story", "Fight", "LongStageTitle"} {
		t.Run(name, func(t *testing.T) {
			f, err := os.Open("../../../tests/E7MTestset/ADB/Default/EpisodePush/" + name + ".png")
			if err != nil {
				t.Fatal(err)
			}
			defer f.Close()
			img, err := png.Decode(f)
			if err != nil {
				t.Fatal(err)
			}
			band := iconBand(img)
			var s progress
			if band == "" || !s.slide(band, 1) || !s.slide(band, 1) || s.slide(band, 1) {
				t.Fatal("相同图标组合不能恢复滑动额度")
			}
		})
	}
}

func TestStageRegions(t *testing.T) {
	for _, tc := range []struct {
		name        string
		rail, clear bool
	}{{"Cleared", true, false}, {"Locked", true, false}, {"Team", false, false}, {"PowerWarning", false, false},
		{"Victory", false, true}, {"Mvp", false, false}, {"Failed", false, false}, {"skip_hint", false, false}, {"resource_loading", false, false}} {
		t.Run(tc.name, func(t *testing.T) {
			f, err := os.Open("../../../tests/E7MTestset/ADB/Default/EpisodePush/" + tc.name + ".png")
			if err != nil {
				t.Fatal(err)
			}
			defer f.Close()
			img, err := png.Decode(f)
			if err != nil {
				t.Fatal(err)
			}
			if visibleStageRail(img) != tc.rail {
				t.Fatal("unexpected swipe rail")
			}
			box, ok := clearBounds(img)
			if ok != tc.clear || (ok && box != [4]int{526, 432, 237, 30}) {
				t.Fatalf("unexpected CLEAR area %v %v", box, ok)
			}
		})
	}
}

func TestDateResetsViewOnly(t *testing.T) {
	s := progress{LastRow: "old row", Completed: 7, Slides: 25, Reversals: 1, Unmoved: 1, Direction: 1, AutoClicked: true}
	fresh := s.resetView()
	want := progress{LastRow: "old row", Completed: 7, Slides: 25, Reversals: 1, Unmoved: 1, Direction: 1}
	if fresh != want || fresh.slide("fresh row", 1) {
		t.Fatal("日切重置了滑动预算或保留旧关状态", fresh)
	}
}

func TestDateKeepsUnmovedRowLimit(t *testing.T) {
	for _, direction := range []int{1, -1} {
		var s progress
		if !s.slide("A", direction) {
			t.Fatal("首滑被拒绝", s)
		}
		s = s.resetView()
		if !s.slide("A", direction) || s.Slides != 2 {
			t.Fatal("日切后应仅余一次同向滑动", s)
		}
		s = s.resetView().resetView()
		if s.slide("A", direction) || s.Slides != 2 {
			t.Fatal("反复日切后同一行不得继续滑动", s)
		}
	}
}

func TestDateKeepsSearchDirection(t *testing.T) {
	var s progress
	if !s.slide("A", 1) || !s.slide("A", 1) {
		t.Fatal("未到达同一行的上限", s)
	}
	s = s.resetView()
	if s.slide("A", -1) || s.slide("A", 1) {
		t.Fatal("日切后同一行不得反向或重获额度", s)
	}
	if !s.slide("B", 1) || s.Unmoved != 0 || !s.slide("C", -1) || s.Reversals != 1 {
		t.Fatal("新行应允许继续搜索及一次反向", s)
	}
	s = s.resetView()
	if s.slide("D", 1) || s.Slides != 4 {
		t.Fatal("日切后不应允许第二次反向", s)
	}
}
