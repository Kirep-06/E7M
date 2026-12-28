package episode

import (
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func preparedFrame() submitFrame {
	return submitFrame{source: "__EpisodeStartReady", energy: "8/1707", box: maa.Rect{1094, 640, 123, 30}}
}

func TestSubmitLimits(t *testing.T) {
	var s submission
	f := preparedFrame()
	if !s.eligible(startNode, 0, 1) || s.eligible("EpisodeAcceptWarning", 0, 1) {
		t.Fatal("未开战时只可检查本关进行任务")
	}
	var previous string
	now := int64(1)
	for _, node := range []string{startNode, "EpisodeConfirmMissingHero", "EpisodeConfirmEquipment", "EpisodeAcceptWarning"} {
		f.source = "__" + node + "Ready"
		if !s.eligible(node, 0, now) {
			t.Fatal("首次进入当前操作", node)
		}
		s, _ = s.confirm(node, f, f, now)
		deadline := s.Deadline
		for hits := uint64(1); hits <= 2; hits++ {
			if s.eligible(node, hits, now+4000) || !s.observeDispatch(hits, now+800) || s.RetryAt != now+3800 {
				t.Fatal("观察窗口不能从发前的识别时刻开始", node, hits)
			}
			now = s.RetryAt
			if s.eligible(node, hits, now-1) || !s.eligible(node, hits, now) {
				t.Fatal("未满窗口或到达边界", node, hits)
			}
			var ok bool
			s, ok = s.confirm(node, f, f, now+500)
			now += 500
			if !ok || s.Deadline != deadline {
				t.Fatal("补点不能重新计时", node)
			}
		}
		if !s.observeDispatch(3, now+100) {
			t.Fatal("第三击仍需核回执")
		}
		if s.eligible(node, 3, s.RetryAt) || s.eligible(node, 1, deadline) ||
			s.eligible(node, 0, s.RetryAt) || (previous != "" && s.eligible(previous, 1, now)) {
			t.Fatal("不得第四击、超期重试、重置计数或重新提交上一操作", node)
		}
		previous = node
		now += 1000
	}
}

func TestSubmitRequiresStableTarget(t *testing.T) {
	f := preparedFrame()
	s, _ := (submission{}).confirm(startNode, f, f, 1)
	s.observeDispatch(1, 100)
	for _, change := range []func(*submitFrame){
		func(v *submitFrame) { v.energy = "8/1699" },
		func(v *submitFrame) { v.energy = "9/1707" },
		func(v *submitFrame) { v.source = "__EpisodeAcceptWarningReady" },
		func(v *submitFrame) { v.energy = "" },
	} {
		value := f
		change(&value)
		if s.matches(startNode, value) {
			t.Fatal("余额、费用或操作不符", value)
		}
	}
	moved := f
	moved.box[0] += 3
	if next, ok := s.confirm(startNode, f, moved, s.RetryAt); ok || next != s {
		t.Fatal("移动中不能用旧框或改变原有观察期限")
	}
	if _, ok := s.confirm(startNode, moved, moved, s.RetryAt); !ok {
		t.Fatal("新框稳定后可复核")
	}
	if _, ok := s.confirm(startNode, moved, moved, s.Deadline); ok {
		t.Fatal("复拍跨过截止不得提交")
	}
}

func TestSubmitPositionDoesNotReplaceAction(t *testing.T) {
	for _, node := range []string{startNode, "EpisodeConfirmMissingHero", "EpisodeConfirmEquipment", "EpisodeAcceptWarning"} {
		t.Run(node, func(t *testing.T) {
			f := preparedFrame()
			var original submission
			if node != startNode {
				original, _ = original.confirm(startNode, f, f, 1)
				original.observeDispatch(1, 100)
			}
			f.source = "__" + node + "Ready"
			last := f
			last.box[0] += 2
			last.box[1] -= 2
			s, ok := original.confirm(node, f, last, 200)
			if !ok || !s.observeDispatch(1, 300) {
				t.Fatal("首击允许两轴各移动两像素")
			}
			if next, ok := s.confirm(node, last, f, s.RetryAt); !ok || next.Deadline != s.Deadline {
				t.Fatal("补点取本轮新框且不重置期限")
			}
			for _, change := range []func(*submitFrame){
				func(v *submitFrame) { v.box[0]++ },
				func(v *submitFrame) { v.box[1]-- },
				func(v *submitFrame) { v.box[2]++ },
				func(v *submitFrame) { v.box[3]-- },
				func(v *submitFrame) { v.box = maa.Rect{} },
				func(v *submitFrame) { v.source = "other" },
				func(v *submitFrame) { v.energy = "8/1699" },
			} {
				bad := last
				change(&bad)
				if next, ok := original.confirm(node, f, bad, 200); ok || next != original {
					t.Fatal("首击复拍失配不得提交", bad)
				}
				if next, ok := s.confirm(node, bad, f, s.RetryAt); ok || next != s {
					t.Fatal("首帧失配不得使用末帧重置原笔", bad)
				}
			}
		})
	}
}

func TestWarningRequiresDispatch(t *testing.T) {
	f := preparedFrame()
	f.energy = "8/481"
	s, _ := (submission{}).confirm(startNode, f, f, 100)
	if s.observeDispatch(0, 200) || s.eligible("EpisodeAcceptWarning", 0, 300) {
		t.Fatal("不能在开战请求之前代确认")
	}
	s.observeDispatch(1, 400)
	for _, node := range []string{"EpisodeConfirmMissingHero", "EpisodeConfirmEquipment", "EpisodeAcceptWarning"} {
		f.source = "__" + node + "Ready"
		for _, change := range []func(*submitFrame){
			func(v *submitFrame) { v.source = "__EpisodeStartReady" },
			func(v *submitFrame) { v.source = "" },
			func(v *submitFrame) { v.energy = "" },
			func(v *submitFrame) { v.energy = "8/473" },
		} {
			wrong := f
			change(&wrong)
			if n, ok := s.confirm(node, wrong, wrong, 500); ok || n != s {
				t.Fatal("不可代按其他提示或忽略潜在扣费", node, wrong)
			}
		}
		next, ok := s.confirm(node, f, f, 500)
		if !ok || next.Energy != s.Energy {
			t.Fatal("同次开战应保留原体力读数")
		}
		s = next
		s.observeDispatch(1, 600)
	}
}

func TestTutorialBeforeFirstSubmit(t *testing.T) {
	const progressNode = "__EpisodeProgressVisible"
	branch := func(name string) *maa.RecognitionDetail {
		return &maa.RecognitionDetail{Name: progressNode, Algorithm: string(maa.RecognitionTypeOr), Hit: true,
			CombinedResult: []*maa.RecognitionDetail{{Name: "EpisodeClear"}, {Name: name}}}
	}
	var s submission
	tutorial := branch("InSkippableTutorial")
	s.observeBlock(progressNode, tutorial)
	if s != (submission{}) || !s.eligible(startNode, 0, 500) || s.eligible(startNode, 1, 500) ||
		s.eligible("EpisodeConfirmEquipment", 0, 500) {
		t.Fatal("首击前跳教学不能占用次数、记录后继或代确认", s)
	}
	f := preparedFrame()
	s, ok := s.confirm(startNode, f, f, 600)
	if !ok || !s.observeDispatch(1, 700) {
		t.Fatal("重新核对同关后可首次开战")
	}
	s.observeBlock(progressNode, tutorial)
	if s.eligible(startNode, 1, 4000) {
		t.Fatal("已提交请求不能借教学重入")
	}
}

func TestUnknownOrCombatBeforeFirstSubmit(t *testing.T) {
	const name = "__EpisodeProgressVisible"
	for _, children := range [][]*maa.RecognitionDetail{
		nil, {nil}, {{Name: "EpisodeCombatVisible"}}, {{Name: "EpisodeClear"}},
	} {
		var s submission
		s.observeBlock(name, &maa.RecognitionDetail{Name: name, Algorithm: string(maa.RecognitionTypeOr), Hit: true, CombinedResult: children})
		if s.eligible(startNode, 0, 500) {
			t.Fatal("战场或分支不明不能代发开战")
		}
	}
}

func TestLateProgressBlocksOldInput(t *testing.T) {
	f := preparedFrame()
	s, _ := (submission{}).confirm(startNode, f, f, 10)
	s.observeDispatch(1, 500)
	deadline := s.Deadline
	if !s.observeDispatch(1, 4500) || s.Deadline != deadline || s.RetryAt != 3500 || !s.eligible(startNode, 1, 4500) {
		t.Fatal("回跳或网络恢复不得重新计时")
	}
	s.observeProgress("EpisodeConfirmMissingHero")
	if s.eligible(startNode, 1, 4700) || !s.eligible("EpisodeConfirmMissingHero", 0, 4700) {
		t.Fatal("迟到的真实警告优先，不能再点旧开战")
	}
	s.observeProgress("__EpisodeProgressVisible")
	if s.eligible(startNode, 1, 5100) || s.eligible("EpisodeConfirmMissingHero", 0, 5100) || s.observeDispatch(1, deadline) {
		t.Fatal("复拍已见进展后回原屏不能重发")
	}
}
