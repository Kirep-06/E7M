package exploration

import (
	"time"

	"github.com/rs/zerolog/log"
)

// Counts cover direct recognition calls, not the internal leaves of compound nodes.
type recognitionCounts struct{ total, ocr, templates int }

// Only unfinished anomalies survive the callback. Never retain a screenshot or journal.
type recheckSummary struct {
	parent, step, reason string
	list                 int64
	count                int
	started              time.Time
}

func (t *target) reject(id int64, step string, c candidate, now evidence, reason string, cancel bool, reads recognitionCounts, frames int, started time.Time) {
	first, last := c.Box, now.Box
	dx, dy, index := 0, 0, 0
	if reason == "" {
		p, i := c.position(step, now)
		reason, dx, dy, index = p.Reason, p.DX, p.DY, i
		if reason != "identity" {
			first, last = c.targetBoxes()[i], now.targetBoxes()[i]
			if c.first != nil {
				first = c.first.targetBoxes()[i]
			}
		}
	}
	t.mu.Lock()
	r := t.rounds[id]
	s := t.rechecks[id]
	previous := s
	changed := s.step != step || s.parent != r.parent || s.list != r.list || s.reason != reason
	if changed {
		if t.rechecks == nil {
			t.rechecks = make(map[int64]recheckSummary)
		}
		s = recheckSummary{parent: r.parent, step: step, reason: reason, list: r.list, started: started}
	}
	s.count++
	t.rechecks[id] = s
	t.mu.Unlock()
	if !changed {
		return
	}
	if previous.count > 0 {
		previous.report(id, step, "reason_or_list_changed")
	}
	log.Info().Int64("task_id", id).Str("parent", r.parent).Int64("list_id", r.list).Uint64("round", r.number).
		Str("step", step).Str("phase", "before_input").Str("reason", reason).Int("ref", index).
		Interface("first", first).Interface("last", last).Int("dx", dx).Int("dy", dy).
		Int("dw", last[2]-first[2]).Int("dh", last[3]-first[3]).Int("limit", int(positionRisk(step))).
		Int("frames", frames).Int("recognitions", reads.total).Int("ocr", reads.ocr).Int("templates", reads.templates).
		Int64("elapsed_ms", time.Since(started).Milliseconds()).Bool("called", false).Bool("reobserve", cancel).Msg("次元探查撤销候选")
}

func (t *target) finishRecheck(id int64, step, outcome string) {
	t.mu.Lock()
	s, ok := t.rechecks[id]
	delete(t.rechecks, id)
	t.mu.Unlock()
	if !ok {
		return
	}
	s.report(id, step, outcome)
}

func (s recheckSummary) report(id int64, step, outcome string) {
	if step != "" && step != s.step {
		outcome = "transition"
	}
	log.Info().Int64("task_id", id).Str("parent", s.parent).Int64("list_id", s.list).Str("step", s.step).Str("reason", s.reason).
		Int("rounds", s.count).Int64("elapsed_ms", time.Since(s.started).Milliseconds()).Str("outcome", outcome).Str("next_step", step).Msg("次元探查复拍异常汇总")
}
