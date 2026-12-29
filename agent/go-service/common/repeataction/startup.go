package repeataction

import (
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// JumpBack 会为每次回跳重新计时。逐轮执行原候选列表，只有真正重新拉起
// 或开始补丁下载才进入下一段等待。子任务的失败不能当作等待超时重启。
type startupWait struct{}

func (*startupWait) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil {
		return false
	}
	entry := "OpenGameWaitRound"
	if arg.CurrentTaskName == "OpenGamePatchWait" {
		entry = "OpenGamePatchRound"
	} else if arg.CurrentTaskName != "StartUpGameWait" {
		return false
	}
	stage, err := ctx.GetNode(arg.CurrentTaskName)
	if err != nil || stage == nil || stage.Timeout == nil || *stage.Timeout <= 0 {
		return false
	}
	deadline := time.Now().Add(time.Duration(*stage.Timeout) * time.Millisecond)
	if entry == "OpenGamePatchRound" {
		raw, err := ctx.GetAnchor("__E7MPatchDeadline")
		if err != nil {
			return false
		}
		original, err := time.Parse(time.RFC3339Nano, raw)
		if err != nil {
			return false
		}
		if original.Before(deadline) {
			deadline = original
		}
	}
	task := ctx.GetTasker()
	local := startupContext(ctx)
	if task == nil || local == nil {
		return false
	}
	round, err := local.GetNode(entry)
	if err != nil || round == nil || len(round.Next) == 0 {
		return false
	}
	resume := make(map[string]bool)
	for i, item := range round.Next {
		resume[item.Name] = item.JumpBack
		round.Next[i].JumpBack = false
	}
	for !task.Stopping() {
		remaining := time.Until(deadline).Milliseconds()
		if remaining <= 0 {
			break
		}
		result, err := local.RunTask(entry, map[string]any{
			entry: map[string]any{"next": round.Next, "timeout": remaining},
		})
		if err != nil || result == nil || !result.Status.Success() || len(result.Nodes) < 2 || task.Stopping() {
			return false
		}
		first, err := result.Nodes[1].GetDetail()
		if err != nil || first == nil {
			return false
		}
		jump, known := resume[first.Name]
		if !known {
			// 框架也会记录超时的父节点。只有 on_error 的终点能证明需要复核。
			last, err := result.Nodes[len(result.Nodes)-1].GetDetail()
			if err != nil || last == nil || last.Name != "OpenGameWaitExpired" {
				return false
			}
			break
		}
		if !jump {
			return true
		}
		if first.Name == "OpenGameNetwork" && waitNetwork(local, task, entry, nil, deadline) != interrupted {
			return false
		}
	}
	// 复核和重启从原上下文开始，不能继承本轮去掉 JumpBack 的 next。
	if task.Stopping() || entry == "OpenGamePatchRound" {
		return false
	}
	result, err := ctx.RunTask("OpenGameRecheck")
	return err == nil && result != nil && result.Status.Success() && !task.Stopping()
}

func startupContext(ctx *maa.Context) *maa.Context {
	local := ctx.Clone()
	if local == nil {
		return nil
	}
	// 加载页的中断正文位于另一行，按钮和倒计时与版本检查相同。只扩展本次等待。
	if local.OverridePipeline(map[string]any{"__ScenePrivateVersion": map[string]any{"any_of": []string{"__ScenePrivateVersionMessage", "OpenGameStartupInterrupted"}}}) != nil {
		return nil
	}
	return local
}
