package exploration

import "testing"

func TestCostReturn(t *testing.T) {
	chosen := box{499, 84, 135, 47}
	back := box{15, 5, 37, 42}
	for _, tc := range []struct {
		hero    string
		enabled bool
		want    string
		failed  bool
	}{
		{"Ras", false, "Ras", true},
		{"ShadowRose", true, "ShadowRose", true},
		{"Ras", true, "ShadowRose", false},
	} {
		s := journal{Party: [4]string{tc.hero}, Choice: chosen}
		if s.costReturn(tc.enabled, box{}, back).Box != (box{}) || s.costReturn(tc.enabled, chosen, box{}).Box != (box{}) || s.CostFailed || s.Party[0] != tc.hero {
			t.Fatal("missing selection or return control triggered cost fallback")
		}
		p := s.costReturn(tc.enabled, chosen, back)
		if p.Kind != tc.hero || p.Box != back || len(p.Choices) != 1 || p.Choices[0] != chosen || s.Party[0] != tc.want || s.CostFailed != tc.failed || s.Hired != 0 {
			t.Fatalf("%+v: %+v", tc, p)
		}
	}
}

func TestSelectedRecruitActiveFrame(t *testing.T) {
	for _, name := range []string{"RasSelected.png", "Clip48Hire.png"} {
		f := readTestFrame(t, "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"+name)
		if got := f.maskedButton(box{930, 615, 320, 90}, 300, 64, 18, 6, restRefs.exit); got != (box{938, 628, 300, 64}) {
			t.Errorf("%s active button %v", name, got)
		}
	}
}
