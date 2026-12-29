package repeataction

import (
	"encoding/json"
	"os"
	"sync/atomic"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type offlineInput struct {
	maa.BlankController
	sent atomic.Int32
}

// A controller can reject an already issued input. It must still consume a slot.
func (c *offlineInput) ClickKey(key int32) bool {
	return key == 27 && c.sent.Add(1)%3 != 2
}

// TestInputContext exercises the native context contract, not a mock task-ID map.
func TestInputContext(t *testing.T) {
	dir := os.Getenv("E7M_MAA_LIB")
	if dir == "" {
		t.Skip("set E7M_MAA_LIB to the installed MaaFramework library directory")
	}
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	check(maa.Init(maa.WithLibDir(dir), maa.WithLogDir(t.TempDir()), maa.WithStdoutLevel(maa.LoggingLevelError)))
	defer maa.Release()
	t.Log(maa.Version())
	device := &offlineInput{}
	ctrl, err := maa.NewCustomController(device)
	check(err)
	defer ctrl.Destroy()
	job, err := ctrl.PostConnect()
	check(err)
	if !job.Wait().Success() {
		t.Fatal("blank controller connection failed")
	}
	res, err := maa.NewResource()
	check(err)
	defer res.Destroy()
	task, err := maa.NewTasker()
	check(err)
	defer task.Destroy()
	check(task.BindResource(res))
	check(task.BindController(ctrl))
	// RunTask copies parent overrides, but hit counts and runtime anchors are shared.
	policy := inputPolicy{After: []string{}}
	check(res.RegisterCustomAction("Probe", maa.CustomActionFunc(func(ctx *maa.Context, arg *maa.CustomActionArg) bool {
		read := func(want uint64, step any) bool {
			n, err := ctx.GetNode("Child")
			if err != nil || n == nil {
				t.Errorf("child node: %v", err)
				return false
			}
			hits, err := ctx.GetHitCount("Child")
			t.Logf("task=%d node=%s hits=%d attach=%v", arg.TaskID, arg.CurrentTaskName, hits, n.Attach)
			if err != nil || hits != want || n.Attach["step"] != step {
				t.Errorf("want hits=%d step=%v, error=%v", want, step, err)
				return false
			}
			return true
		}
		write := func(step uint64) bool {
			if err := ctx.OverridePipeline(map[string]any{"Child": map[string]any{"attach": map[string]any{"step": step}}}); err != nil {
				t.Error(err)
				return false
			}
			return true
		}
		if arg.CurrentTaskName == "Child" {
			hits, err := ctx.GetHitCount("Child")
			if err != nil || !read(hits, float64(0)) || !write(hits) || !read(hits, float64(hits)) {
				return false
			}
			// The second child fails after reserving an input. The fourth must be denied.
			allowed := policy.reserve(ctx, "Child", "", 3, true)
			if allowed != (hits <= 3) {
				t.Errorf("hit %d allowed=%v", hits, allowed)
			}
			if !allowed {
				return false
			}
			result, err := runInput(ctx, maa.Rect{}, map[string]any{"type": "ClickKey", "param": map[string]any{"key": 27}})
			t.Logf("issued=%d result=%v error=%v", device.sent.Load(), result != nil && result.Success, err)
			return err == nil && result != nil && result.Success
		}
		if !read(0, nil) || !write(0) {
			return false
		}
		if _, err := ctx.GetAnchor("__E7MInput_Child"); err == nil {
			t.Error("prior root leaked")
		}
		for i := uint64(1); i <= 4; i++ {
			d, err := ctx.RunTask("Child")
			if err != nil || d == nil || d.Status.Success() != (i == 1 || i == 3) || !read(i, float64(0)) {
				t.Errorf("child %d: %v", i, err)
				return false
			}
			raw, err := ctx.GetAnchor("__E7MInput_Child")
			var u inputUsage
			if err != nil || json.Unmarshal([]byte(raw), &u) != nil || u.Sent[""] != min(int(i), 3) {
				t.Errorf("child %d usage=%s, err=%v", i, raw, err)
				return false
			}
		}
		// 子任务中恢复网络只清网络操作的次数、待核窗口和期限。
		if !clearNetworkInputs(ctx) || policy.reserve(ctx, "Child", "", 3, true) {
			t.Error("network recovery reset the business input budget")
			return false
		}
		return true
	})))
	node := map[string]any{"action": "Custom", "custom_action": "Probe", "pre_delay": 0, "post_delay": 0}
	for root := range 2 {
		j, err := task.PostTask("Parent", map[string]any{"Parent": node, "Child": node})
		check(err)
		if !j.Wait().Success() {
			t.Fatal("context probe task failed")
		}
		if device.sent.Load() != 3*int32(root+1) {
			t.Fatalf("unexpected Esc count %d", device.sent.Load())
		}
	}
}
