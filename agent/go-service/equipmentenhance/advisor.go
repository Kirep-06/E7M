// Ported from TiezhuToolboxPRO, Copyright (c) 2026 Moon. See LICENSE.Tiezhu (MIT).
// https://github.com/Mooooooon/TiezhuToolboxPRO/tree/24cd6992c84860fb376f68964ec9069a13950b4b/src/TiezhuToolbox/Modules
// Ocr/EquipmentScoreCalculator.cs and Recommend/{EquipmentRules,EnhancementAdvisor}.cs.
package equipmentenhance

import "math"

// Value 只含已生效数值。OCR 需要先确认百分号，无法确认的跳数用 -1 表示。
type stat struct {
	Name    string
	Value   int
	Percent bool
	Rolls   int
}

type equipment struct {
	Level, Enhance     int
	Quality, Part, Set string
	Main               stat
	Subs               []stat
}

type advice struct {
	Kind            string
	Score, Reforged float64
	Reason          string
}

// points 同时算出词条分和重铸增量，未知数据不能参与淘汰判定。
func (s stat) points() (value, bonus float64, ok bool) {
	if s.Value <= 0 || s.Rolls < 0 || s.Rolls > 5 {
		return 0, 0, false
	}
	v, n := float64(s.Value), s.Rolls
	switch s.Name {
	case "攻击力", "防御力", "生命值":
		if s.Percent {
			return v, [...]float64{1, 3, 4, 5, 7, 8}[n], true
		}
		switch s.Name {
		case "攻击力":
			return v * 3.46 / 39, 0, true
		case "防御力":
			return v * 4.99 / 31, 0, true
		default:
			return v * 3.09 / 174, 0, true
		}
	case "效果命中", "效果抗性":
		return v, [...]float64{1, 3, 4, 5, 7, 8}[n], s.Percent
	case "速度":
		return v * 2, [...]float64{0, 1, 2, 3, 4, 4}[n] * 2, !s.Percent
	case "暴击率":
		return v * 1.5, [...]float64{1, 2, 3, 4, 5, 6}[n] * 1.5, s.Percent
	case "暴击伤害":
		return v * 1.125, [...]float64{1, 2, 3, 4, 6, 7}[n] * 1.125, s.Percent
	}
	return 0, 0, false
}

// scoreSubs 保留铁柱逐项相加、最后按 C# Math.Round(sum, 2) 舍入的顺序。
func scoreSubs(subs []stat) (score, reforged float64, ok bool) {
	if len(subs) < 2 || len(subs) > 4 {
		return 0, 0, false
	}
	for _, sub := range subs {
		value, bonus, valid := sub.points()
		if !valid {
			return 0, 0, false
		}
		score += value
		reforged += value + bonus
	}
	return math.RoundToEven(score*100) / 100, math.RoundToEven(reforged*100) / 100, true
}

// 稀有 +9/+12、英雄 +12 新增词条，不产生跳数。读取与评分共用同一约束。
func (e equipment) subLayout() (count, rolls int) {
	initial := map[string]int{"稀有": 2, "英雄": 3, "传说": 4}[e.Quality]
	if initial == 0 {
		return 0, 0
	}
	n := e.Enhance / 3
	count = max(initial, min(n, 4))
	return count, n + initial - count
}

func validEquipment(e equipment) bool {
	if e.Level != 85 && e.Level != 88 || e.Enhance < 0 || e.Enhance > 15 || e.Main.Rolls != 0 {
		return false
	}
	switch e.Set {
	case "命中套装", "攻击套装", "追击套装", "夹攻套装", "反击套装", "暴击套装", "破灭套装", "防御套装", "免疫套装", "生命值套装", "全力套装", "开战套装", "穿透套装", "愤怒套装", "抵抗套装", "逆袭套装", "复仇套装", "回击套装", "伤口套装", "守护套装", "速度套装", "激流套装", "吸血套装", "弱化套装":
	default:
		return false
	}
	count, expected := e.subLayout()
	if count == 0 || len(e.Subs) != count {
		return false
	}
	if !validMain(e.Part, e.Main) {
		return false
	}
	rolls := 0
	for i, s := range e.Subs {
		if !validSub(e.Main, e.Subs[:i], s) {
			return false
		}
		rolls += s.Rolls
	}
	return rolls == expected
}

func validMain(part string, main stat) bool {
	if _, _, ok := main.points(); !ok {
		return false
	}
	switch part {
	case "武器", "头盔", "铠甲":
		if main.Percent || main.Name != map[string]string{"武器": "攻击力", "头盔": "生命值", "铠甲": "防御力"}[part] {
			return false
		}
	case "项链", "戒指", "鞋子":
		switch main.Name {
		case "速度":
			if part != "鞋子" {
				return false
			}
		case "效果命中", "效果抗性":
			if part != "戒指" {
				return false
			}
		case "暴击率", "暴击伤害":
			if part != "项链" {
				return false
			}
		}
	default:
		return false
	}
	return true
}

func validSub(main stat, prior []stat, sub stat) bool {
	if _, _, ok := sub.points(); !ok || main.Name == sub.Name && main.Percent == sub.Percent {
		return false
	}
	for _, s := range prior {
		if s.Name == sub.Name && s.Percent == sub.Percent {
			return false
		}
	}
	return true
}

// 铁柱无需求库分支。主属性不参与副属性分或赌速。
func advise(e equipment) advice {
	if !validEquipment(e) {
		return advice{Kind: "unknown"}
	}
	score, reforged, ok := scoreSubs(e.Subs)
	if !ok {
		return advice{Kind: "unknown"}
	}
	a := advice{Kind: "discard", Score: score, Reforged: reforged}
	speed := 0
	for _, s := range e.Subs {
		if s.Name == "速度" {
			speed = s.Value
		}
	}
	boots := e.Part == "鞋子"
	if e.Set == "速度套装" && (boots && e.Main.Name != "速度" || !boots && speed == 0) {
		a.Reason = "速度套装"
		return a
	}
	fixed := (boots || e.Part == "戒指" || e.Part == "项链") && !e.Main.Percent && e.Main.Name != "速度"
	n := e.Enhance / 3
	required := []int{3, 6, 9, 12, 12, 15}[n]
	if e.Quality == "传说" {
		required = []int{3, 3, 6, 9, 12, 15}[n]
	}
	byScore := score >= float64(24+n*6)
	if e.Level == 88 {
		byScore = score >= float64(28+n*7)
	} else if n == 5 {
		byScore = reforged >= 65
	}
	if !fixed && byScore {
		a.Kind = "continue"
	} else if !boots && speed >= required {
		a.Kind = "gamble"
	} else {
		a.Reason = "分数或主属性"
		return a
	}
	if n == 5 {
		a.Kind = "keep"
		if e.Level == 85 {
			a.Kind = "reforge"
		}
	}
	return a
}
