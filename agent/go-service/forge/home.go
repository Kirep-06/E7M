// Package forge supplies frame comparisons for the Artena Forge pipeline.
package forge

import (
	"encoding/json"
	"image"
	"strconv"
	"strings"
	"time"

	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type recognition struct{}

var _ maa.CustomRecognitionRunner = &recognition{}

// 仅保存本次任务内需要跨帧比较的数据。每次 Run 只处理当前截图，不持有框架句柄。
type memory struct {
	Count                         int `json:"count"`
	Minutes                       int `json:"minutes"`
	Started, FeverAt              int64
	FeverClicks                   int
	FeverMissing                  bool
	StockMask, WorkMask           uint64
	Stock, Capacity, Last         int
	SaleStock, SaleCapacity       int
	SaleReady                     bool
	Quest                         string
	QuestAt                       int64
	QuestTotal, QuestClicks       int
	NewSeen, Gate, Verified, Lost bool
	Arrow                         bool
	Stable, Changed               page
	UpgradeInterrupts             [3]uint64
}

func loadMemory(ctx *maa.Context) (memory, bool) {
	data, err := ctx.GetNodeJSON("ArtenaForge")
	if err != nil {
		log.Error().Err(err).Msg("读取铁匠铺任务失败")
		return memory{}, false
	}
	var n struct{ Attach memory }
	if err = json.Unmarshal([]byte(data), &n); err != nil {
		log.Error().Err(err).Msg("解析铁匠铺设置失败")
		return memory{}, false
	}
	return n.Attach, true
}

type resetView struct{}

var _ maa.CustomActionRunner = &resetView{}

func (*resetView) Run(ctx *maa.Context, _ *maa.CustomActionArg) bool {
	if ctx == nil {
		return false
	}
	s, ok := loadMemory(ctx)
	if !ok {
		return false
	}
	// 战败后须等技能升级才能再挑战。日切只清空画面缓存，不解除这一限制。
	progress := memory{
		Count: s.Count, Minutes: s.Minutes, Started: s.Started, Last: -1, Lost: s.Lost,
		QuestAt: s.QuestAt, Quest: s.Quest, QuestTotal: s.QuestTotal, QuestClicks: s.QuestClicks,
		FeverAt: s.FeverAt, FeverClicks: s.FeverClicks,
	}
	if err := ctx.OverridePipeline(map[string]any{
		"ArtenaForge": map[string]any{"attach": progress},
	}); err != nil {
		log.Error().Err(err).Msg("重置铁匠铺画面记录失败")
		return false
	}
	return true
}

// 只比较两次回执观察之间的中断。保留原价签和已发出的升级，不重开操作。
func (s *memory) resumeUpgrade(hits func(string) (uint64, error)) bool {
	var current [3]uint64
	for i, node := range []string{"SceneWaitNetworkExit", "SceneHandleCommonPopup", "ForgeCloseLevel"} {
		n, err := hits(node)
		if err != nil {
			return false
		}
		current[i] = n
	}
	if current != s.UpgradeInterrupts {
		s.Changed = page{}
		s.UpgradeInterrupts = current
	}
	return true
}

func (*recognition) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil || !image.Rect(0, 0, 1280, 720).In(a.Img.Bounds()) {
		return nil, false
	}
	before, ok := loadMemory(ctx)
	if !ok {
		return nil, false
	}
	s := before
	if a.CustomRecognitionName == "ForgeSold" {
		full, err := ctx.RunRecognition("ForgeFull", a.Img)
		if err != nil || full == nil || full.Hit {
			return nil, false
		}
	}
	if a.CustomRecognitionName == "ForgeAdvanced" && !s.resumeUpgrade(ctx.GetHitCount) {
		return nil, false
	}
	valid := true
	b, hit := s.check(a, func(node string) string {
		value, ok := readFrame(ctx, a.Img, node)
		valid = valid && ok
		return value
	})
	if !valid || !s.save(ctx, a, before) || !hit {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: b}, true
}

func (s memory) save(ctx *maa.Context, a *maa.CustomRecognitionArg, before memory) bool {
	if s != before {
		overrides := map[string]any{"ArtenaForge": map[string]any{"attach": s}}
		if err := ctx.OverridePipeline(overrides); err != nil {
			log.Error().Err(err).Msg("记录铁匠铺画面失败")
			return false
		}
	}
	// 未到时和不限时均返回未命中，也要检查是否到了进度提示时机。
	if a.CustomRecognitionName == "ForgeTimeUp" && s.Started > 0 {
		userlog.Update(ctx, a.TaskID, func(report userlog.Reporter) userlog.Message {
			if r, ok := report.(*timeReport); ok {
				return r.tick(s.Started, s.Minutes, time.Now().UnixMilli())
			}
			return nil
		})
	}
	return true
}

// 反向条件需要区分正常未命中与框架读取失败。
func readFrame(ctx *maa.Context, img image.Image, node string) (string, bool) {
	d, err := ctx.RunRecognition(node, img)
	if err != nil || d == nil || d.Name != node {
		log.Error().Err(err).Str("node", node).Msg("铁匠铺识别失败")
		return "", false
	}
	if !d.Hit {
		return "", true
	}
	if d.Results != nil && d.Results.Best != nil {
		if o, ok := d.Results.Best.AsOCR(); ok {
			return strings.TrimSpace(o.Text), true
		}
	}
	if maa.RecognitionType(d.Algorithm) == maa.RecognitionTypeOCR {
		return "", false
	}
	return node, true
}

func fraction(text string) (int, int) {
	left, right, ok := strings.Cut(text, "/")
	x, e1 := strconv.Atoi(left)
	y, e2 := strconv.Atoi(right)
	if !ok || e1 != nil || e2 != nil || x < 0 || y <= 0 || x > y {
		return 0, 0
	}
	return x, y
}

// 首页只在件数字形变化时做 OCR。满箱有独立标识，开箱后按面板读数复核。
func (s *memory) due(x, capacity int) bool {
	return x > 0 && (x == capacity || s.Count > 0 && x >= s.Count)
}

func (s *memory) check(a *maa.CustomRecognitionArg, text func(string) string) (maa.Rect, bool) {
	img, b := a.Img, a.Roi
	switch a.CustomRecognitionName {
	case "ForgeTimeUp":
		if s.Started == 0 {
			s.Started = time.Now().UnixMilli()
			s.Last = -1
		}
		return b, s.Minutes > 0 && time.Now().UnixMilli()-s.Started >= int64(s.Minutes)*60000
	case "ForgeFeverInterval":
		// 有效命中后框架的 rate_limit 不负责限频。只在当前截图仍可启动时接受下一击。
		s.FeverMissing = false
		now := time.Now().UnixMilli()
		if s.FeverClicks >= 3 || now-s.FeverAt < (5*time.Second).Milliseconds() || text("ForgeFull") != "" {
			return b, false
		}
		s.FeverClicks++
		s.FeverAt = now
		return b, true
	case "ForgeSaleDue":
		return b, s.saleDue(a, text)
	case "ForgeBoxDue", "ForgeBelowThreshold":
		return b, s.boxDue(a, text)
	case "ForgeSold":
		return b, s.sold(text("ForgeStock"))
	case "ForgeSaleReady", "ForgeSameHints", "ForgeSamePanel":
		return b, s.retryCheck(a.CustomRecognitionName, img, text)
	case "ForgeProgress":
		return b, s.progress(img)
	case "ForgeClaimable", "ForgeClaimed":
		return s.questCheck(a.CustomRecognitionName, b, text)
	case "ForgeFreshHints", "ForgeCanChallenge", "ForgeLost":
		return b, s.challengeCheck(a.CustomRecognitionName, text)
	}
	return s.cardCheck(a.CustomRecognitionName, img, b)
}

func (s *memory) saleDue(a *maa.CustomRecognitionArg, text func(string) string) bool {
	stamp := ink(a.Img, 838, 613, 128, 29, 115)
	cached := s.StockMask == stamp && s.Capacity != 0
	if !cached {
		s.Stock, s.Capacity = fraction(text("ForgeStock"))
		s.StockMask = stamp
	}
	// 刚检查过突破条件时先复核首页升级提示，避免少量补产反复打断突破。满箱走独立入口。
	hit := !s.Verified && s.due(s.Stock, s.Capacity)
	if !cached || hit {
		log.Debug().Int64("task_id", a.TaskID).Str("component", a.CustomRecognitionName).
			Int("stock", s.Stock).Int("capacity", s.Capacity).Int("threshold", s.Count).
			Bool("cached", cached).Bool("verified", s.Verified).Bool("matched", hit).Msg("首页库存出售判断")
	}
	return hit
}

// 仅供独立箱页判定。已从首页确认达标的本批不能再因箱内数字而关闭。
func (s *memory) boxDue(a *maa.CustomRecognitionArg, text func(string) string) bool {
	if s.SaleReady {
		return a.CustomRecognitionName == "ForgeBoxDue"
	}
	x, y := fraction(text("ForgeBoxCount"))
	due := s.due(x, y)
	log.Debug().Int64("task_id", a.TaskID).Str("component", a.CustomRecognitionName).
		Int("stock", x).Int("capacity", y).Int("threshold", s.Count).Bool("valid", y > 0).
		Bool("due", due).Msg("保管箱库存复核")
	if y == 0 {
		return false
	}
	// 关箱和补点只读本帧，不能把无效库存当成低于阈值。
	if a.CustomRecognitionName == "ForgeBelowThreshold" {
		return !due
	}
	if due {
		s.SaleStock, s.SaleCapacity = x, y
		return true
	}
	// 银币浮字可能遮住首页数字。以保管箱实数为准，等待库存字形变化后再读。
	s.Stock, s.Capacity = x, y
	return false
}

// 本批资格只用一次。箱内有效读数优先作为售后基线，不能再拿它审一次出售阈值。
// 缺少箱内读数时保留首页记录。满箱标记本身没有件数，不能伪造售后成功。
func (s *memory) submitSale(stock string) {
	s.SaleReady = false
	if x, y := fraction(stock); y > 0 {
		s.SaleStock, s.SaleCapacity = x, y
	}
}

func (s *memory) sold(stock string) bool {
	x, y := fraction(stock)
	// 生产可能已恢复。仅回到首页、箱满未变或容量不符都不能确认上一批售出。
	if y == 0 || y != s.SaleCapacity || x >= s.SaleStock {
		return false
	}
	s.SaleStock, s.SaleCapacity = 0, 0
	// 每次确认售出都重置狂热次数，点击间隔仍从上次点击算起。
	s.FeverClicks, s.FeverMissing = 0, false
	s.SaleReady = false
	s.Verified, s.Gate, s.Capacity = false, false, 0
	s.Last = -1
	return true
}

func (s *memory) progress(img image.Image) bool {
	// 右下角短暂飘字会让一次 OCR 高于后续真值。中间装备剩余数值变化也能证明仍在生产。
	if s.Capacity == 0 {
		return false
	}
	work := ink(img, 559, 552, 164, 25, 155)
	if s.Stock == s.Last && s.WorkMask == work {
		return false
	}
	s.Last, s.WorkMask = s.Stock, work
	return true
}

func (s memory) questDue(now int64) bool {
	return s.QuestAt == 0 || now-s.QuestAt >= (30*time.Second).Milliseconds()
}

func (s *memory) questCheck(name string, b maa.Rect, text func(string) string) (maa.Rect, bool) {
	x, y := fraction(text("ForgeQuestCount"))
	if name == "ForgeClaimable" && s.QuestTotal == 0 && (y == 0 || x != y) {
		return b, false
	}
	q := strings.TrimSpace(strings.TrimPrefix(text("ForgeQuest"), "任务"))
	// 编号可缺失。上次点击时进度为满额，任一有效变化都可确认。
	changed := s.QuestTotal > 0 && ((q != "" && s.Quest != "" && q != s.Quest) ||
		(y > 0 && (x != s.QuestTotal || y != s.QuestTotal)))
	if changed {
		s.Verified, s.Gate = false, false
		s.Quest, s.QuestTotal, s.QuestClicks = "", 0, 0
	}
	if name == "ForgeClaimed" {
		return b, changed
	}
	if s.QuestTotal > 0 && s.Quest == "" && q != "" {
		// 编号首次可读只能补齐原记录，不能据此重置同一笔的点击次数。
		s.Quest = q
	}
	if y == 0 || x != y || s.QuestClicks >= 3 {
		return b, false
	}
	if q != "" {
		s.Quest = q
	}
	s.QuestTotal = y
	s.QuestClicks++
	return maa.Rect{1000, 90, 38, 28}, true
}

func (s *memory) challengeCheck(name string, text func(string) string) bool {
	switch name {
	case "ForgeFreshHints":
		// 金色箭头持续可见时仍需重新开窗，游戏会在关窗后将新技能补到前面。
		// N 是新内容标记，同一标记只检查一次。四项达标后另做一次升级检查。
		arrow := text("ForgeUpgradeArrow") != ""
		newSkill := text("ForgeUpgradeNew") != ""
		gate := text("ForgeGate") != ""
		fresh := arrow || newSkill && !s.NewSeen || gate && !s.Gate && !s.Lost
		s.NewSeen, s.Gate = newSkill, gate
		if !gate {
			s.Verified = false
		}
		if fresh {
			s.Verified = false
			s.Stable, s.Changed = page{}, page{}
		}
		return fresh
	case "ForgeCanChallenge":
		ok := s.Verified && !s.Lost && text("ForgeUpgradeArrow") == ""
		s.Verified = false
		return ok
	case "ForgeLost":
		s.Lost = true
		return true
	}
	return false
}
