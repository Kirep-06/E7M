// Statistics icons and color bounds from pelierze/EAB 7d08d2e,
// src/chaos/node_observer.py:summary_controls (GPL-3.0, see NOTICE).
package exploration

import _ "embed"

// RGB from the existing pipeline templates in the order below.
//
//go:embed summary.rgb
var summaryPixels string

func (f *frame) summaryClose() box {
	refs := summaryPixels
	var found box
	for _, m := range []struct {
		key   string
		size  int
		limit float64
	}{
		{"ExpeditionSummary", 80 * 94, .12},
		{"SummaryNodesIcon", 80 * 80, .12},
		{"SummaryFragmentsIcon", 68 * 72, .12},
		{"SummaryLootIcon", 80 * 80, .12},
		{"SummaryClose", 15 * 15, .18},
	} {
		ref := refs[:m.size*3]
		refs = refs[m.size*3:]
		found = box{}
		for _, b := range f.all(m.key) {
			if !f.restColor(b, ref, m.limit) {
				continue
			}
			if found != (box{}) {
				return box{}
			}
			found = b
		}
		if found == (box{}) || f.invalid {
			return box{}
		}
	}
	return found
}

// Only the defeat action supplies this evidence. Cold summary recovery
// must still read a valid count before it can credit a clear.
func (s *journal) score(read func() int) (int, bool) {
	if s.Defeat {
		if s.Settled {
			return -1, false
		}
		s.Settled = true
		s.Success = false
		return -1, true
	}
	n := read()
	return n, s.closeRound(n)
}
