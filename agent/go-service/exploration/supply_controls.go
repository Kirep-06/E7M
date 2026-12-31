// Supply controls adapted from pelierze/EAB 7d08d2e, src/chaos/node_observer.py
// and template_masks.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import _ "embed"

// Masked RGB, row-major: supply_menu_first, supply_first_disabled,
// supply_menu_first_variant, supply_loot_variant, closed/open chest, done.
//
//go:embed supply_masks.rgb
var supplyMasks string

var supplyRefs = func() struct{ active, disabled, closed, open, done string } {
	var active, disabled []byte
	for i := 0; i < len(supplyEdges); i += 6 {
		active = append(active, supplyEdges[i:i+3]...)
		disabled = append(disabled, supplyEdges[i+3:i+6]...)
	}
	const chest = 120 * 35 * 3
	data := supplyMasks[4*rowBytes:]
	return struct{ active, disabled, closed, open, done string }{string(active), string(disabled), data[:chest], data[chest : 2*chest], data[2*chest:]}
}()

type supplyControls struct{ top, bottom, loot, leave, check box }

func (f *frame) supplyChest() bool {
	for _, marker := range []struct{ name, ref string }{{"SupplyChestClosed", supplyRefs.closed}, {"SupplyChestOpen", supplyRefs.open}} {
		for _, b := range f.all(marker.name) {
			if f.restColor(b, marker.ref, .055) {
				return true
			}
		}
	}
	return false
}

func (f *frame) fixedSupplyRows() (active, valid bool) {
	top := f.restRow(258)
	for _, ref := range []string{restRefs.rows[0], supplyMasks[:rowBytes], supplyMasks[rowBytes : 2*rowBytes], supplyMasks[2*rowBytes : 3*rowBytes]} {
		if restScore(top, ref, true, 0) < .9 {
			continue
		}
		bottom := f.restRow(368)
		active = restScore(bottom, supplyRefs.active, false, .055) >= .9 || restScore(bottom, supplyMasks[3*rowBytes:4*rowBytes], false, .055) >= .9
		return active, active || restScore(bottom, supplyRefs.disabled, false, .09) >= .9
	}
	return false, false
}

func (f *frame) supplyControls() supplyControls {
	if !f.supplyChest() {
		return supplyControls{}
	}
	m := supplyControls{leave: f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit)}
	if m.leave == (box{}) {
		return supplyControls{}
	}
	var active bool
	m.top, m.bottom, active = f.supplyRows()
	var area []box
	// A disabled row in a valid dynamic stack must not be reclassified by
	// the fixed masks. Only fall back when the stack could not be located.
	if supplyStack(m.top, m.bottom) {
		area = []box{m.bottom}
	} else {
		var valid bool
		active, valid = f.fixedSupplyRows()
		if !valid {
			return supplyControls{}
		}
		m.top, m.bottom = box{905, 258, menuW, menuH}, box{905, 368, menuW, menuH}
	}
	for _, b := range f.all("SupplyDone", area...) {
		if !f.restColor(b, supplyRefs.done, .12) {
			continue
		}
		if m.check != (box{}) {
			return supplyControls{}
		}
		m.check = b
	}
	if active && m.check == (box{}) {
		m.loot = m.bottom
	}
	return m
}

func (f *frame) supplyIdentity(m supplyControls) sample {
	return f.sample(box{m.bottom[0], m.bottom[1], menuW, 12})
}
