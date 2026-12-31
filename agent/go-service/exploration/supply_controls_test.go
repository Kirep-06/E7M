package exploration

import (
	"os"
	"path/filepath"
	"testing"
)

func TestSupplyMaskedRows(t *testing.T) {
	// Clip51 retains the complete stack despite the first row missing the
	// fixed mask. A color-only fallback would lose both actions on this clip.
	for _, tc := range []struct {
		name                 string
		active, stack, fixed bool
	}{
		{"Clip48SupplyLoot", true, true, true},
		{"Clip51SupplyMenu", true, true, false},
		{"SupplyVariantEN", true, true, true},
		{"Clip51SupplyDone", false, true, false},
		{"Clip51SupplyCards", false, false, false},
		{"Explore00519", false, false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := readTestFrame(t, "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"+tc.name+".png")
			active, valid := f.fixedSupplyRows()
			top, bottom, dynamic := f.supplyRows()
			if active != (tc.active && tc.fixed) || valid != tc.fixed || dynamic != tc.active || supplyStack(top, bottom) != tc.stack {
				t.Fatalf("fixed active=%t valid=%t, dynamic active=%t stack=%v/%v", active, valid, dynamic, top, bottom)
			}
			if !tc.stack {
				return
			}
			chest := f.restColor(box{590, 515, 120, 35}, supplyRefs.open, .055) || f.restColor(box{590, 515, 120, 35}, supplyRefs.closed, .055)
			leave := f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit)
			done := f.restColor(box{1174, 396, 40, 42}, supplyRefs.done, .12)
			if !chest || leave != (box{938, 628, 300, 64}) || done == tc.active {
				t.Fatal("invalid chest, exit or completion mark", chest, leave, done)
			}
		})
	}
	if d := os.Getenv("E7M_EAB_RAW"); d != "" {
		for name, want := range map[string]bool{"supply_menu_local_live.png": true, "supply_done_live.png": false} {
			f := readTestFrame(t, filepath.Join(d, name))
			if active, valid := f.fixedSupplyRows(); !valid || active != want {
				t.Fatal(name, active, valid)
			}
		}
	}
}
