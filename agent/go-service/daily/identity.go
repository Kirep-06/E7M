// Package daily 将日常任务的后续操作绑定到本次任务已经确认的对象。
package daily

import (
	"slices"
	"strings"

	"e7m/agent/go-service/pkg/maaregister"
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Register 注册只读判据，不执行记名或调量动作。
func Register() {
	maaregister.Recognition("SummonSameHero", &summonResult{voice: true})
	maaregister.Recognition("SummonSameResult", &summonResult{})
	maaregister.Recognition("ShopEnergyAfterPlus", &quantity{prior: "__ShopEnergyPlus"})
	maaregister.Recognition("ShopEnergyAfterMax", &quantity{prior: "__ShopEnergyMax"})
}

type summonResult struct{ voice bool }
type quantity struct{ prior string }

// GetLatestNode 可能取到上次任务。仅接受当前根实际完成的唯一对应节点。
func previous(ctx *maa.Context, names ...string) *maa.RecognitionDetail {
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil
	}
	id := ctx.GetTaskJob().ID()
	root, err := task.GetTaskDetail(id)
	if err != nil || root == nil || root.ID != id || id <= 0 {
		return nil
	}
	var result *maa.RecognitionDetail
	for _, name := range names {
		n, err := task.GetLatestNode(name)
		if err != nil || n == nil || !slices.ContainsFunc(root.Nodes, func(r maa.NodeRef) bool { return r.ID() == n.ID }) {
			continue
		}
		if result != nil || !n.RunCompleted || n.Name != name || n.Recognition == nil || !n.Recognition.Hit || n.Recognition.Name != name {
			return nil
		}
		result, err = recogtarget.Unwrap(ctx, n.Recognition)
		if err != nil {
			return nil
		}
	}
	return result
}

func text(d *maa.RecognitionDetail) string {
	if d == nil || d.Results == nil || d.Results.Best == nil || len(d.Results.Filtered) != 1 || d.Results.Filtered[0] == nil {
		return ""
	}
	a, ok := d.Results.Best.AsOCR()
	b, valid := d.Results.Filtered[0].AsOCR()
	if !ok || !valid || a == nil || b == nil || a.Text != b.Text || a.Box != b.Box {
		return ""
	}
	return strings.TrimSpace(a.Text)
}

func (s *summonResult) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil {
		return nil, false
	}
	old := previous(ctx, "__SummonLogHero", "__SummonLogArtifact")
	if old == nil || len(old.CombinedResult) != 2 {
		return nil, false
	}
	kind, other := "__SummonHero", "__SummonArtifact"
	if old.Name == "__SummonLogArtifact" {
		if s.voice {
			return nil, false
		}
		kind, other = other, kind
	}
	current, err := ctx.RunRecognition(kind, arg.Img)
	if err != nil || current == nil || !current.Hit {
		return nil, false
	}
	conflict, err := ctx.RunRecognition(other, arg.Img)
	if err != nil || conflict == nil || conflict.Hit {
		return nil, false
	}
	name, err := ctx.RunRecognition("__SummonName", arg.Img)
	if err != nil || name == nil || !name.Hit || text(name) == "" || text(name) != text(old.CombinedResult[1]) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: name.Box}, true
}

func (q *quantity) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil {
		return nil, false
	}
	old := previous(ctx, q.prior)
	if old == nil || len(old.CombinedResult) < 3 {
		return nil, false
	}
	before := text(old.CombinedResult[2])
	if before != "1/2" && before != "1/3" {
		return nil, false
	}
	now, err := ctx.RunRecognition("__ShopEnergyQuantity", arg.Img)
	if err != nil || now == nil || !now.Hit {
		return nil, false
	}
	want := "2" + before[1:]
	if q.prior == "__ShopEnergyMax" && before == "1/3" {
		want = "3/3"
	}
	if text(now) != want {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: now.Box}, true
}
