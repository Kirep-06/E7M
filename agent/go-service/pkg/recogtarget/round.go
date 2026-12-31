package recogtarget

import (
	"sync"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 同一列表的普通候选共用首图。复拍一旦开始，即使业务最终未提交，
// 后排也不能基于旧图决策。只保存列表标识，不保存 Context 或截图。
type roundKey struct {
	context, node, list int64
	number              uint64
}

type candidateRound struct {
	key   roundKey
	items []maa.NextItem
	used  bool
}

type roundSink struct {
	mu    sync.Mutex
	tasks map[int64][]*candidateRound
}

// Rounds 同时注册为上下文和根任务事件接收者。
var Rounds = &roundSink{tasks: make(map[int64][]*candidateRound)}

func (s *roundSink) OnNodeNextList(ctx *maa.Context, status maa.EventStatus, d maa.NodeNextListDetail) {
	if d.TaskID <= 0 || d.ContextID <= 0 || d.NodeID <= 0 || d.ListID <= 0 || d.Round == 0 {
		return
	}
	// RunTask 子列表有自己的 TaskID 和直接父 ID，识别回调只收到根 ID。
	// 取根时不持有锁，二层以上也不依靠父 ID 猜测。
	root := d.TaskID
	if d.ParentTaskID != 0 || d.TaskParent != nil {
		if ctx == nil {
			return
		}
		root = ctx.GetTaskJob().ID()
		if root <= 0 {
			return
		}
	}
	key := roundKey{d.ContextID, d.NodeID, d.ListID, d.Round}
	s.mu.Lock()
	defer s.mu.Unlock()
	stack := s.tasks[root]
	if status == maa.EventStatusStarting {
		for _, r := range stack {
			if r.key == key {
				r.used = true
				return
			}
		}
		s.tasks[root] = append(stack, &candidateRound{key: key, items: d.List})
		return
	}
	if len(stack) == 0 || stack[len(stack)-1].key != key {
		return
	}
	if len(stack) == 1 {
		delete(s.tasks, root)
	} else {
		s.tasks[root] = stack[:len(stack)-1]
	}
}

func (s *roundSink) OnTaskerTask(_ *maa.Tasker, status maa.EventStatus, d maa.TaskerTaskDetail) {
	if status == maa.EventStatusSucceeded || status == maa.EventStatusFailed || status == maa.EventStatusCancelled {
		root := d.TaskID
		s.mu.Lock()
		delete(s.tasks, root)
		s.mu.Unlock()
	}
}

func (s *roundSink) current(id int64) *candidateRound {
	s.mu.Lock()
	defer s.mu.Unlock()
	stack := s.tasks[id]
	if len(stack) == 0 || stack[len(stack)-1].used {
		return nil
	}
	return stack[len(stack)-1]
}

// RoundAvailable 仅供外层后排判断，不能用于复拍内部的纯来源或取反条件。
func RoundAvailable(id int64) bool { return Rounds.current(id) != nil }

// RoundConsumed 区分已消费的首图和没有候选列表的独立只读识别。不能用于授权输入。
func RoundConsumed(id int64) bool {
	Rounds.mu.Lock()
	defer Rounds.mu.Unlock()
	stack := Rounds.tasks[id]
	return len(stack) > 0 && stack[len(stack)-1].used
}

// InvalidateRound 供有专用复拍流程的识别器撤销共用首图。迟到的通知不能取消新轮或子列表。
func InvalidateRound(id, context, node, list int64, number uint64) {
	r := Rounds.current(id)
	if r != nil && r.key == (roundKey{context, node, list, number}) {
		Rounds.consume(id, r)
	}
}

func (s *roundSink) consume(id int64, r *candidateRound) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	stack := s.tasks[id]
	if r == nil || r.used || len(stack) == 0 || stack[len(stack)-1] != r {
		return false
	}
	r.used = true
	return true
}

func (r *candidateRound) contains(ctx *maa.Context, name string) bool {
	for _, item := range r.items {
		n := item.Name
		if item.Anchor {
			var err error
			n, err = ctx.GetAnchor(n)
			if err != nil {
				continue
			}
		}
		if n == name {
			return true
		}
	}
	return false
}

func (*roundSink) OnNodePipelineNode(*maa.Context, maa.EventStatus, maa.NodePipelineNodeDetail) {}

// E7MSkipEmptyNodeEvents 仅允许构建适配跳过下方三个空回调。增加处理逻辑时移除此声明。
func (*roundSink) E7MSkipEmptyNodeEvents() {}

func (*roundSink) OnNodeRecognitionNode(*maa.Context, maa.EventStatus, maa.NodeRecognitionNodeDetail) {
}
func (*roundSink) OnNodeActionNode(*maa.Context, maa.EventStatus, maa.NodeActionNodeDetail)   {}
func (*roundSink) OnNodeRecognition(*maa.Context, maa.EventStatus, maa.NodeRecognitionDetail) {}
func (*roundSink) OnNodeAction(*maa.Context, maa.EventStatus, maa.NodeActionDetail)           {}
