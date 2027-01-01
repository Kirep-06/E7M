package arena

import (
	"encoding/json"
	"image"
	"image/draw"
	"image/png"
	"os"
	"slices"
	"testing"
	"time"
)

func refreshList(t testing.TB) *image.RGBA {
	t.Helper()
	f, err := os.Open("../../../tests/E7MTestset/ADB/Default/Arena/OpponentList.png")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	src, err := png.Decode(f)
	if err != nil {
		t.Fatal(err)
	}
	img := image.NewRGBA(src.Bounds())
	draw.Draw(img, img.Rect, src, src.Bounds().Min, draw.Src)
	return img
}

func TestRefreshIndependentFrames(t *testing.T) {
	img := refreshList(t)
	var s refresh
	now := time.Now()
	if s.stable(img, now) || s.stable(img, now) || !s.stable(img, now) {
		t.Fatal("expected two unchanged comparisons")
	}
	for i := range img.Pix {
		img.Pix[i] ^= 255
	}
	if s.stable(img, now) || s.stable(img, now) || !s.stable(img, now) {
		t.Fatal("a changed list must restart observation")
	}
	if s.stable(image.NewRGBA(image.Rect(0, 0, 640, 360)), now) {
		t.Fatal("resizing must reset the reference")
	}
	s.finish(true)
	if s.stable(img, now) {
		t.Fatal("a new batch must start with no reference")
	}
}

func BenchmarkRefreshStable(b *testing.B) {
	img := refreshList(b)
	var s refresh
	now := time.Now()
	s.stable(img, now)
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		s.stable(img, now)
	}
}

// The roster and refresh button can stay identical while a row turns gold.
// The refresh recognizer checks the choice on the same frame before saving portraits.
func TestRefreshSourceRejectsNewChoice(t *testing.T) {
	nodes := map[string]struct {
		Recognition string
		AnyOf       []any             `json:"any_of"`
		AllOf       []json.RawMessage `json:"all_of"`
	}{}
	for _, file := range []string{"Flow", "Recognition"} {
		data, err := os.ReadFile("../../../assets/resource/pipeline/Arena/" + file + ".json")
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(data, &nodes); err != nil {
			t.Fatal(err)
		}
	}
	source := nodes["__ArenaRefreshSource"]
	if source.Recognition != "And" || len(source.AllOf) != 2 ||
		string(source.AllOf[0]) != `"__ArenaCanRefresh"` || string(source.AllOf[1]) != `"__ArenaListClear"` {
		t.Fatal("refresh must require the refresh button and the opponent list")
	}
	for name, conflicts := range map[string][]string{
		refreshConflict:           {"__ArenaSelectionVisible", "__ArenaCanFirst", "__ArenaCanSecond", "__ArenaCanThird"},
		"__ArenaSelectionVisible": {"__ArenaSelected1", "__ArenaSelected2", "__ArenaSelected3", "__ArenaChallenge"},
	} {
		for _, conflict := range conflicts {
			if nodes[name].Recognition != "Or" || !slices.Contains(nodes[name].AnyOf, any(conflict)) {
				t.Errorf("%s does not reject %s", name, conflict)
			}
		}
	}
}

func TestTabAndPortraitEvidence(t *testing.T) {
	if !exclusiveTab(true, 60, 7) || !exclusiveTab(false, 7, 60) || exclusiveTab(true, 60, 8) || exclusiveTab(false, 60, 60) || exclusiveTab(true, 60, 60) || exclusiveTab(false, 0, 0) {
		t.Fatal("页签互斥边界错误")
	}
	read := func(name string) []byte {
		f, err := os.Open("../../../tests/E7MTestset/ADB/Default/Arena/" + name + ".png")
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		img, err := png.Decode(f)
		if err != nil {
			t.Fatal(err)
		}
		return portraits(img)
	}
	a, b := read("ThreeLosses"), read("Players")
	if changedPortraits(a, nil) || changedPortraits(a, a) || !changedPortraits(a, b) {
		t.Fatal("头像缺失、重复或整组变化判定错误")
	}
	c := slices.Clone(a)
	for _, i := range []int{0, 1, 4, 5} {
		copy(c[i*portraitBytes:(i+1)*portraitBytes], b[i*portraitBytes:(i+1)*portraitBytes])
		if changedPortraits(a, c) != (i == 5) {
			t.Fatalf("两行各两个头像边界错误: %d", i)
		}
	}
}

func TestRefreshReceiptAndDeadline(t *testing.T) {
	now := time.Now()
	s := refresh{phase: "__ArenaRefreshGold", limit: 1, batches: 1, batchEnd: now.Add(batchWindow), end: now.Add(65 * time.Second), progress: now}
	if s.expired(now.Add(29*time.Second)) || !s.expired(now.Add(batchWindow)) || s.paid != 0 {
		t.Fatal("确认未生效不能计次或重开批次")
	}
	s.phase = "__ArenaRefreshFree"
	if s.finish(false) != "__ArenaPvpList" || s.paid != 0 {
		t.Fatal("免费换组不能扣金币次数")
	}
	s.phase = "__ArenaRefreshGold"
	s.batches++
	if s.finish(false) != "__ArenaLeaveList" || s.paid != 1 {
		t.Fatal("最后一组仍无目标时应结束")
	}
	s = refresh{phase: "__ArenaRefreshGold", limit: 1, batches: 1}
	if s.finish(true) != "__ArenaPvpList" || s.paid != 1 || s.batches != 0 {
		t.Fatal("最后一组有目标时仍可挑战")
	}
}
