package exploration

import "testing"

func TestRestMenuReferences(t *testing.T) {
	const dir = "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"
	for _, tc := range []struct {
		name   string
		active bool
	}{
		{"RestUpgrade.png", true},
		{"RestCompleted.png", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := readTestFrame(t, dir+tc.name)
			row := f.restStack()
			if row != (box{905, 148, 330, 94}) || f.activeMenuRow(row, restRefs.pair) != tc.active {
				t.Fatalf("dynamic first row %v, want active=%t", row, tc.active)
			}
			if got := f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit); got != (box{938, 628, 300, 64}) {
				t.Fatalf("exit frame %v", got)
			}
			top := f.restRow(148)
			active := restScore(top, restRefs.rows[0], false, .055)
			disabled := restScore(top, restRefs.rows[1], false, .09)
			if (active >= .9) != tc.active || !tc.active && disabled < .9 {
				t.Fatalf("fixed active %.3f disabled %.3f", active, disabled)
			}
			// The incident frame needs dynamic recovery: its second row
			// misses the fixed mask. The completed scene matches both paths.
			if _, ok := f.fixedRestRows(); ok == tc.active {
				t.Fatalf("unexpected fixed scene match: %t", ok)
			}
			if f.restDialog() {
				t.Fatal("camp mistaken for a dialog")
			}
		})
	}
}
