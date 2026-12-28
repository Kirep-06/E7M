package equipmentenhance

import "testing"

func TestPendingCandidates(t *testing.T) {
	refund := batch{Pending: "enhance", Target: 15}
	if !refund.eligible("EquipmentClosePowderRefund") {
		t.Fatal("pending enhancement must allow a proven refund")
	}
	refund.refundClosed = true
	if refund.eligible("EquipmentClosePowderRefund") || !refund.eligible("EquipmentEvaluate") {
		t.Fatal("a bright page or network return must not rearm the same refund")
	}
	refund.refundClosed = false
	for _, pending := range []string{"", "preview", "sale", "enter", "dialog"} {
		refund.Pending = pending
		if refund.eligible("EquipmentClosePowderRefund") {
			t.Fatal("refund without pending enhancement")
		}
	}
	s := batch{options: options{Limit: 2, Sell: true, Continue: true}, Count: 1, Target: 3}
	for pending, want := range map[string]string{
		"enter": "EquipmentEvaluate", "enhance": "EquipmentEvaluate", "menu": "EquipmentTier",
		"preview": "EquipmentSubmit", "dialog": "EquipmentConfirm", "sale": "EquipmentReturned", "back": "EquipmentReturned",
	} {
		s.Pending = pending
		for _, name := range []string{"EquipmentEvaluate", "EquipmentTier", "EquipmentSubmit", "EquipmentSale",
			"EquipmentConfirm", "EquipmentReturned", "EquipmentStartItem", "EquipmentSelect", "EquipmentAuto", "EquipmentBack"} {
			if s.eligible(name) != (name == want) {
				t.Fatalf("%s: unexpected eligibility for %s", pending, name)
			}
		}
	}
	s.Pending, s.Sell = "dialog", false
	if s.eligible("EquipmentConfirm") {
		t.Fatal("sale disabled")
	}
}

func TestVisibleQueue(t *testing.T) {
	// 用不同的特征向量表示可区分的卡片，只测顺序与任务记录，不模拟图像识别。
	tag := func(i int) cell {
		v := make([]int, 10)
		v[i] = 1
		return cell{Icon: v, Stats: v}
	}
	a, b, c, d, e, f, g := tag(0), tag(1), tag(2), tag(3), tag(4), tag(5), tag(6)
	gridOf := func(cells ...cell) grid { return grid{Cells: cells} }
	start := gridOf(a, b, c, d)
	t.Run("same slot with a different item or selection", func(t *testing.T) {
		first := candidate{state: batch{View: start, Pending: "select", Index: 1}}
		last := first
		last.state.View = gridOf(a, e, c, d)
		if sameCandidate(first, last) {
			t.Fatal("changed card in the same slot")
		}
		last = first
		last.state.View.Selected = 1
		if sameCandidate(first, last) || !sameCandidate(first, first) {
			t.Fatal("selection mismatch")
		}
	})
	t.Run("disabled sale returns without removing the item", func(t *testing.T) {
		s := batch{options: options{Limit: 2, Sell: true}, Count: 1, Pending: "back",
			View: start, Index: 1, Queue: []cell{c, d}, Decision: advice{Kind: "discard"}}
		if !s.advance(start, false) || s.Index != 2 || s.Stop != "" || s.Kept != 1 || s.Sold != 0 || s.Reforge != 0 {
			t.Fatalf("expected original successor after disabled sale: %+v", s)
		}
		s.Count, s.Pending, s.Decision = 2, "back", advice{Kind: "discard"}
		if !s.advance(start, false) || s.Stop != "limit" || s.Kept != 2 || s.Sold != 0 {
			t.Fatalf("disabled sale exceeded item limit: %+v", s)
		}
		s = batch{options: options{Limit: 2, Sell: true}, Count: 1, Pending: "back",
			View: start, Index: 3, Decision: advice{Kind: "discard"}}
		if !s.advance(start, false) || s.Stop != "lost" || s.Kept != 1 || s.Sold != 0 {
			t.Fatalf("last cell must not wrap around: %+v", s)
		}
	})
	s := batch{options: options{Limit: 50}, Count: 1, View: start, Queue: []cell{b, c, d}}
	for i, next := range []grid{gridOf(b, c, d, e), gridOf(c, d, e, f), gridOf(d, e, f, g)} {
		s.Pending = "sale"
		if !s.advance(next, true) || s.Sold != i+1 || s.Index != 0 || s.Stop != "" || !same(s.View.Cells[0], tag(i+1)) {
			t.Fatalf("shift %d", i)
		}
		s.Count++
	}
	s = batch{options: options{Limit: 50}, Count: 1, View: start, Index: 1, Enhanced: true, Queue: []cell{c, d}, Seen: []cell{a}}
	moved := gridOf(a, d, c, e)
	if !s.advance(moved, false) || s.Index != 2 || !s.advance(moved, false) || s.Index != 1 {
		t.Fatal("reorder lost original successors")
	}
	if !s.advance(moved, false) || s.Stop != "lost" {
		t.Fatal("escaped original scope")
	}
	s = batch{options: options{Limit: 50}, Count: 1, View: start, Pending: "sale", Queue: []cell{b, c, d}}
	if !s.advance(gridOf(b, c, d, b), true) || s.Sold != 1 || s.Stop != "lost" {
		t.Fatal("ambiguous successor")
	}
	s = batch{options: options{Limit: 50}, Count: 1, View: gridOf(a, b, b, c), Pending: "sale", Queue: []cell{b, b, c}}
	if s.advance(gridOf(c, b, d, e), true) || s.Sold != 0 || s.Stop != "" {
		t.Fatal("reordering alone does not prove a sale")
	}
	for _, next := range []grid{start, gridOf(b, c, d, a), gridOf(c, b, d, e), gridOf(b, c)} {
		s = batch{options: options{Limit: 1}, Count: 1, View: start, Pending: "sale"}
		if s.advance(next, true) || s.Sold != 0 || s.Stop != "" || len(s.Seen) != 0 || s.Pending != "sale" {
			t.Fatal("unconfirmed sale advanced the batch at item limit")
		}
	}
	s = batch{options: options{Limit: 1}, Count: 1, View: start, Index: 3, Pending: "sale"}
	if s.advance(gridOf(a, b, c, e), true) || s.Sold != 0 {
		t.Fatal("last visible cell has no successor to verify")
	}
	s = batch{options: options{Limit: 1}, Count: 1, View: start, Pending: "sale", Enhanced: true}
	if s.advance(gridOf(b, c, d, cell{Icon: a.Icon, Stats: e.Stats}), true) || s.Sold != 0 {
		t.Fatal("original icon may still belong to the enhanced item")
	}
	s = batch{options: options{Limit: 1}, Count: 1, View: start, Pending: "sale"}
	if !s.advance(gridOf(b, c, d, e), true) || s.Stop != "limit" || s.Sold != 1 {
		t.Fatal("item limit")
	}
}

func TestEquipmentDecisions(t *testing.T) {
	base := equipment{Level: 88, Quality: "传说", Part: "鞋子", Set: "免疫套装", Main: stat{"速度", 9, false, 0},
		Subs: []stat{{"生命值", 9, true, 0}, {"防御力", 9, true, 0}, {"效果抗性", 9, true, 0}, {"效果命中", 9, true, 0}}}
	if advise(base).Kind != "continue" {
		t.Fatal("initial score")
	}
	next := base
	next.Subs = append([]stat(nil), base.Subs...)
	next.Enhance = 4
	next.Main.Value = 16
	next.Subs[0] = stat{"生命值", 16, true, 1}
	s := batch{Pending: "enhance", Target: 3, Current: base}
	other := next
	other.Set = "速度套装"
	if s.evaluate(other) || s.Pending != "enhance" || s.Upgrades != 0 {
		t.Fatal("different set was counted as an upgrade")
	}
	other = next
	other.Subs = append([]stat(nil), next.Subs...)
	other.Subs[1].Value++
	if s.evaluate(other) || s.Pending != "enhance" || s.Upgrades != 0 {
		t.Fatal("unrolled stat changed on another item")
	}
	if s.readyToScore(0) || !s.readyToScore(4) || !s.evaluate(next) || s.Current.Enhance != 4 || !s.eligible("EquipmentAuto") || s.Upgrades != 1 {
		t.Fatal("extra experience")
	}
	if s.eligible("EquipmentSale") {
		t.Fatal("sale after continue")
	}
	s.Pending, s.Target = "enhance", 6
	if s.readyToScore(4) || !s.readyToScore(6) {
		t.Fatal("old stage")
	}
	next.Enhance = 15
	next.Main.Value = 45
	next.Subs = []stat{{"生命值", 24, true, 2}, {"防御力", 16, true, 1}, {"效果抗性", 9, true, 0}, {"效果命中", 21, true, 2}}
	if a := advise(next); a.Kind != "keep" || a.Score != 70 {
		t.Fatalf("final %+v", a)
	}
	next.Subs[0].Rolls = 1
	if advise(next).Kind != "unknown" {
		t.Fatal("missing roll")
	}
	base.Subs = base.Subs[:2]
	if advise(base).Kind != "unknown" {
		t.Fatal("missing lines")
	}
	base.Quality = "稀有"
	base.Level = 85
	s = batch{}
	if !s.evaluate(base) || s.Stop != "prompt" || s.eligible("EquipmentSale") || s.eligible("EquipmentBack") {
		t.Fatal("main speed counted")
	}
	s = batch{options: options{Sell: true}}
	if !s.evaluate(base) || !s.eligible("EquipmentSale") || !s.eligible("EquipmentBack") || s.Kept != 0 {
		t.Fatal("enabled sale")
	}
	base.Part = "戒指"
	base.Main = stat{"攻击力", 100, false, 0}
	base.Subs[0] = stat{"速度", 3, false, 0}
	if advise(base).Kind != "gamble" {
		t.Fatal("speed exception")
	}
	base.Subs[0].Value = 2
	s = batch{}
	if !s.evaluate(base) || s.Stop != "prompt" || s.eligible("EquipmentSale") {
		t.Fatal("below speed threshold")
	}
	base.Level = 90
	if advise(base).Kind != "unknown" {
		t.Fatal("unsupported level")
	}
}
