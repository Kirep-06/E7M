package equipmentenhance

import "testing"

func TestEquipmentSetReadings(t *testing.T) {
	// 同一背包相邻两格的强化页读数，分别对应锁定和未锁定的英雄鞋。
	e := equipment{
		Level: 85, Quality: "英雄", Part: "鞋子", Set: "复仇套装",
		Main: stat{"速度", 8, false, 0},
		Subs: []stat{{"效果命中", 7, true, 0}, {"暴击伤害", 6, true, 0}, {"暴击率", 4, true, 0}},
	}
	if a := advise(e); a.Kind != "discard" || a.Score != 19.75 {
		t.Fatalf("locked boots: %+v", a)
	}
	e.Set = "未知套装"
	if a := advise(e); a.Kind != "unknown" {
		t.Fatalf("unknown set must not be scored: %+v", a)
	}
	e.Set = "伤口套装"
	e.Subs = []stat{{"效果命中", 8, true, 0}, {"生命值", 8, true, 0}, {"防御力", 8, true, 0}}
	if a := advise(e); a.Kind != "continue" || a.Score != 24 {
		t.Fatalf("next boots: %+v", a)
	}
}

func TestScoreSubs(t *testing.T) {
	for _, tc := range []struct {
		name            string
		subs            []stat
		score, reforged float64
	}{
		{
			"固定攻防生命不增加重铸分",
			[]stat{{"攻击力", 39, false, 1}, {"防御力", 31, false, 2}, {"生命值", 174, false, 2}},
			11.54, 11.54,
		},
		{
			"先相加再向偶数舍入",
			[]stat{{"暴击伤害", 5, true, 0}, {"暴击率", 5, true, 0}},
			13.12, 15.75,
		},
		{
			"速度五跳只加四速",
			[]stat{{"速度", 21, false, 5}, {"效果命中", 7, true, 0}, {"攻击力", 8, true, 0}, {"暴击伤害", 6, true, 0}},
			63.75, 74.88,
		},
		{
			"逐条按跳数累计",
			[]stat{{"效果抗性", 16, true, 1}, {"暴击伤害", 19, true, 2}, {"暴击率", 12, true, 2}, {"速度", 4, false, 0}},
			63.38, 74.25,
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			score, reforged, ok := scoreSubs(tc.subs)
			if !ok || score != tc.score || reforged != tc.reforged {
				t.Fatalf("scoreSubs = (%v, %v, %v), want (%v, %v, true)", score, reforged, ok, tc.score, tc.reforged)
			}
		})
	}
}
