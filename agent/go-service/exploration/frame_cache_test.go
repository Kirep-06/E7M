package exploration

import (
	"bytes"
	"encoding/json"
	"errors"
	"image"
	"image/color"
	"image/draw"
	"os"
	"reflect"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type frameProbe struct {
	frameContext
	calls     int
	name      string
	img       image.Image
	overrides []any
	err       error
}

func (p *frameProbe) RunRecognition(name string, img image.Image, overrides ...any) (*maa.RecognitionDetail, error) {
	p.calls++
	p.name, p.img, p.overrides = name, img, overrides
	return &maa.RecognitionDetail{Name: name, Hit: name == prefix+"LootChoice"}, p.err
}

func TestVisualReadsAreFrameLocal(t *testing.T) {
	ctx := &frameProbe{}
	f := frame{ctx: ctx}
	for range 2 {
		if f.has("Modal") || !f.has("LootChoice") {
			t.Fatal("lost miss or hit")
		}
	}
	if ctx.calls != 2 || f.reads.total != 2 {
		t.Fatal("expected one read per static predicate")
	}
	for range 2 {
		f.read("Modal", box{10, 20, 30, 40})
		f.read("LevelPopup")
	}
	if ctx.calls != 6 {
		t.Fatal("overrides and custom nodes must run independently")
	}
	fresh := frame{ctx: ctx}
	ctx.err = errors.New("service disconnected")
	if fresh.has("LootChoice") || !fresh.invalid || ctx.calls != 7 || len(fresh.visual) != 0 {
		t.Fatal("new capture reused prior evidence or cached an error")
	}
}

func TestPatchScope(t *testing.T) {
	full := image.NewRGBA(image.Rect(0, 0, 1280, 720))
	src := loadRecruitImage(t, "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/Clip48Hire.png")
	draw.Draw(full, full.Bounds(), src, image.Point{}, draw.Src)
	ctx := &frameProbe{}
	f := frame{ctx: ctx, img: full}
	for _, area := range []box{routeArea([]box{{893, 464, 91, 89}}), {350, 75, 60, 395}, {0, 490, 1280, 230}} {
		_, origin := f.patchMatch("NodeRest", area)
		view := ctx.img.(*image.RGBA)
		want := image.Pt(area[0], area[1])
		if origin != want || view.Bounds().Size() != image.Pt(area[2], area[3]) || ctx.name != prefix+"PatchNodeRest" || len(ctx.overrides) != 0 {
			t.Fatal("changed search rectangle", area, origin, view.Bounds(), ctx.name)
		}
		if &view.Pix[0] != &full.Pix[full.PixOffset(want.X, want.Y)] || view.Stride != full.Stride {
			t.Fatal("expected a lossless view of the same frame")
		}
	}
	if _, origin := f.patchMatch("NodeRest", box{-1, 60, 60, 130}); origin != (image.Point{}) || len(ctx.overrides) != 1 || ctx.img != full || ctx.name != prefix+"NodeRest" {
		t.Fatal("invalid rectangle bypassed original matcher")
	}
}

func TestPatchRecognitionMatchesOriginal(t *testing.T) {
	raw, err := os.ReadFile("../../../assets/resource/pipeline/DimensionalExploration/Recognition.json")
	if err != nil {
		t.Fatal(err)
	}
	var nodes map[string]map[string]any
	if err = json.Unmarshal(raw, &nodes); err != nil {
		t.Fatal(err)
	}
	raw, err = os.ReadFile("../../../assets/resource/pipeline/DimensionalExploration/Patch.generated.json")
	if err != nil {
		t.Fatal(err)
	}
	if err = json.Unmarshal(raw, &nodes); err != nil {
		t.Fatal(err)
	}
	keys := []string{"Forbidden", "RewardEdge", "ShopName", "Balance", "OfferCost", "PayCost", "RankDigit",
		"EventConfirmFrame", "EventCancelFrame", "RestDone", "SupplyDone", "ShopSold", "ShopSoldKR", "BattleLootIcon", "BattleRankIcon"}
	for _, role := range roles {
		keys = append(keys, "Class"+role)
	}
	for _, kind := range priority {
		keys = append(keys, "Node"+kind)
	}
	for _, key := range keys {
		original, patch := nodes[prefix+key], nodes[prefix+"Patch"+key]
		delete(original, "roi")
		if original == nil || !reflect.DeepEqual(original, patch) {
			t.Errorf("%s patch changed recognition beyond ROI", key)
		}
	}
}

func TestTemplateCacheContentAndBudget(t *testing.T) {
	load := func(name string) []byte {
		raw, err := os.ReadFile("../../../assets/resource/image/DimensionalExploration/" + name + ".png")
		if err != nil {
			t.Fatal(err)
		}
		return raw
	}
	var c templateCache
	raw := load("RankPanel")
	first, err := c.decode(raw)
	if err != nil {
		t.Fatal(err)
	}
	if same, err := c.decode(bytes.Clone(raw)); err != nil || same != first {
		t.Fatal("decoded identical bytes twice")
	}
	if _, err = c.decode(raw[:8]); err == nil {
		t.Fatal("read failure used stale image")
	}
	if changed, err := c.decode(load("HeroDestina")); err != nil || changed == first {
		t.Fatal("did not honor replacement template")
	}
	full := templateCache{items: make([]decodedTemplate, 32)}
	full.items[0].raw = []byte("oldest")
	if _, err = full.decode(raw); err != nil || len(full.items) != 32 || full.items[0].raw != nil {
		t.Fatal("entry count did not evict oldest template")
	}
	large := templateCache{size: templateBudget, items: []decodedTemplate{{size: templateBudget}}}
	if _, err = large.decode(raw); err != nil || large.size > templateBudget || len(large.items) != 1 || large.items[0].img == nil {
		t.Fatal("byte budget did not evict oldest template")
	}
}

func TestPixelRGBPreservesPremultiplication(t *testing.T) {
	for _, img := range []draw.Image{image.NewRGBA(image.Rect(1, 2, 3, 4)), image.NewNRGBA(image.Rect(1, 2, 3, 4)), image.NewGray(image.Rect(1, 2, 3, 4))} {
		for _, alpha := range []uint8{0, 1, 127, 255} {
			img.Set(1, 2, color.NRGBA{R: 253, G: 91, B: 15, A: alpha})
			r, g, b, _ := img.At(1, 2).RGBA()
			x, y, z := pixelRGB(img, 1, 2)
			if x != int(r>>8) || y != int(g>>8) || z != int(b>>8) {
				t.Fatal("color precision changed")
			}
		}
	}
}

func TestSettlementCacheLifetime(t *testing.T) {
	raw, err := os.ReadFile("../../../assets/resource/image/DimensionalExploration/HeroDestina.png")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(templateImages.clear)
	load := func() image.Image {
		img, err := templateImages.decode(raw)
		if err != nil {
			t.Fatal(err)
		}
		return img
	}
	g := &target{
		motion:   map[int64]sample{7: {1}, 8: {2}},
		rounds:   map[int64]round{7: {number: 9}},
		rechecks: map[int64]recheckSummary{7: {step: "Again"}},
	}
	previous := load()
	g.releaseSettlement(7)
	if g.motion[7] != nil || g.motion[8][0] != 2 || g.rounds[7].number != 9 || g.rechecks[7].step != "Again" {
		t.Fatal("settlement affected retry state or another task")
	}
	if templateImages.items != nil || templateImages.size != 0 {
		t.Fatal("settlement retained template references")
	}
	next := load()
	if previous == next || !reflect.DeepEqual(previous, next) {
		t.Fatal("reload changed pixels or retained the original image")
	}
	g.OnTaskerTask(nil, maa.EventStatusSucceeded, maa.TaskerTaskDetail{TaskID: 9, Entry: "Other"})
	g.OnTaskerTask(nil, maa.EventStatusStarting, maa.TaskerTaskDetail{TaskID: 10, Entry: root})
	if load() != next {
		t.Fatal("unrelated task or task start evicted templates")
	}
	for _, status := range []maa.EventStatus{maa.EventStatusSucceeded, maa.EventStatusFailed, maa.EventStatusCancelled} {
		g.OnTaskerTask(nil, status, maa.TaskerTaskDetail{TaskID: 10, Entry: root})
		if templateImages.items != nil || templateImages.size != 0 {
			t.Fatalf("terminal status %v retained templates", status)
		}
		load()
	}
}

func TestTemplateCacheConcurrentRelease(t *testing.T) {
	raw, err := os.ReadFile("../../../assets/resource/image/DimensionalExploration/RankPanel.png")
	if err != nil {
		t.Fatal(err)
	}
	var c templateCache
	ref, err := c.decode(raw)
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan struct{})
	go func() {
		defer close(done)
		for range 8 {
			c.clear()
		}
	}()
	for range 8 {
		img, err := c.decode(raw)
		if err != nil || !reflect.DeepEqual(img, ref) {
			t.Error("concurrent eviction affected template reader")
		}
	}
	<-done
}
