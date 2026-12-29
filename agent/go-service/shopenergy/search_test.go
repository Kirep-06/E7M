package shopenergy

import "testing"

func TestSearchRetainsUnusedSwipesAcrossReentry(t *testing.T) {
	for _, limit := range []uint64{2, 3} {
		b := searchBudget{Used: make(map[string][2]uint64)}
		for _, tt := range []struct {
			target     string
			hits, want [2]uint64
		}{
			{"A", [2]uint64{}, [2]uint64{limit, limit}},
			{"A", [2]uint64{1, 0}, [2]uint64{limit, limit}},
			{"B", [2]uint64{limit, 1}, [2]uint64{2 * limit, 1 + limit}},
			{"A", [2]uint64{limit + 1, 2}, [2]uint64{limit + 1, 1 + limit}},
			{"A", [2]uint64{limit + 1, limit + 1}, [2]uint64{limit + 1, limit + 1}},
		} {
			if got, ok := b.selectTarget(tt.target, tt.hits, limit); !ok || got != tt.want {
				t.Fatalf("limit %d: %+v, got %v ok=%v", limit, tt, got, ok)
			}
		}
		if _, ok := b.selectTarget("A", [2]uint64{}, limit); ok {
			t.Fatal("accepted reset native counters")
		}
	}
}
