package exploration

import (
	"image/png"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func TestResumeSupplyHandoff(t *testing.T) {
	first, second := box{905, 258, 330, 94}, box{905, 368, 330, 94}
	leave := box{1020, 632, 127, 51}
	seen := candidate{evidence: evidence{Kind: "observe", Box: box{922, 388, 138, 49}, Choices: []box{first, second, leave}, Picture: make(sample, 288)}}
	for _, old := range []journal{{Route: "Event"}, {Pending: true}, {Clears: 1}, {Price: 50}, {Supply: supply{Opens: 1}}, {Supply: supply{Taken: true}}, {Close: lootClose{Attempts: 1}}} {
		s := old
		if s.resumeSupply(seen) || !reflect.DeepEqual(s, old) {
			t.Fatal("replaced prior state", old)
		}
	}
	for _, missing := range []int{0, 1, 2} {
		p := seen
		p.Choices = []box{first, second, leave}
		p.Choices[missing] = box{}
		var s journal
		if s.resumeSupply(p) || s.Route != "" {
			t.Fatal("accepted missing row or exit")
		}
	}
	for _, delta := range []int{-5, -4, 4, 5} {
		row := second
		row[0] += delta
		row[1] -= delta
		if supplyStack(first, row) != (abs(delta) <= 4) {
			t.Fatal("layout tolerance", delta)
		}
	}
	s := journal{Party: [4]string{"Ras", "Helga", "Montmorancy", "Coli"}}
	party := s.Party
	if !s.resumeSupply(seen) || s.Route != "Supply" || s.Party != party || s.Supply.Opens != 0 || s.Supply.selecting() ||
		s.Supply.leaving() || s.Supply.Taken || s.resumeSupply(seen) {
		t.Fatal("read-only handoff issued or repeated an operation")
	}
}

func TestSupplyRoomLayout(t *testing.T) {
	total := 0
	for _, part := range menuOutline {
		total += len(part)
	}
	if total != 756 || len(supplyEdges) != 9792*6 {
		t.Fatal("unexpected EAB feature size", total, len(supplyEdges))
	}
	check := func(path string, want bool) {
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
		f := frame{img: img}
		a, b, ok := f.supplyRows()
		t.Log(filepath.Base(path), a, b, ok)
		if ok != want || want && (a != (box{905, 258, 330, 94}) || b != (box{905, 368, 330, 94})) {
			t.Fatal("unexpected room geometry or active state")
		}
	}
	for _, name := range []string{"MapUpperSupplyA.png", "Explore00519.png", "BattleLootPending.png"} {
		check(filepath.Join("../../../tests/E7MTestset/ADB/Default/DimensionalExploration", name), false)
	}
	// Raw account frames are only available on the local acceptance host.
	if d := os.Getenv("E7M_D6_SUPPLY"); d != "" {
		check(filepath.Join(d, "endstate.png"), true)
		check(filepath.Join(d, "check-back1.png"), true)
		check(filepath.Join(d, "continue-map.png"), false)
	}
	if d := os.Getenv("E7M_EAB_RAW"); d != "" {
		check(filepath.Join(d, "supply_menu_local_live.png"), true)
		check(filepath.Join(d, "supply_done_live.png"), false)
	}
}
