package repeataction

import (
	"os"
	"sync/atomic"
	"testing"

	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 仅用正式框架的空白控制器验证原生识别编号、父子列表和单次读取。
func TestNativeTargetContext(t *testing.T) {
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
	ctrl, err := maa.NewCustomController(&maa.BlankController{})
	check(err)
	defer ctrl.Destroy()
	job, err := ctrl.PostConnect()
	check(err)
	if !job.Wait().Success() {
		t.Fatal("connection failed")
	}
	res, err := maa.NewResource()
	check(err)
	defer res.Destroy()
	task, err := maa.NewTasker()
	check(err)
	defer task.Destroy()
	check(task.BindResource(res))
	check(task.BindController(ctrl))
	if task.AddContextSink(recogtarget.Rounds) == 0 || task.AddSink(recogtarget.Rounds) == 0 {
		t.Fatal("round events")
	}
	var reads, actions atomic.Int32
	check(res.RegisterCustomRecognition("Read", maa.CustomRecognitionFunc(func(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
		reads.Add(1)
		return &maa.CustomRecognitionResult{Box: maa.Rect{100, 100, 20, 30}}, true
	})))
	check(res.RegisterCustomAction("InnerProbe", maa.CustomActionFunc(func(ctx *maa.Context, arg *maa.CustomActionArg) bool {
		original, ok := InnerArg(ctx, arg)
		if !ok || original.CurrentTaskName != "Button" || original.CustomActionParam != `{"index":7}` || original.RecognitionDetail.Name != "Button" || len(original.RecognitionDetail.CombinedResult) != 1 {
			t.Errorf("inner contract: %+v original=%v", arg, original)
			return false
		}
		wrong := *arg
		wrong.TaskID++
		if _, ok := InnerArg(ctx, &wrong); ok {
			t.Error("accepted foreign task")
		}
		wrong = *arg
		wrong.Box[0]++
		if _, ok := InnerArg(ctx, &wrong); ok {
			t.Error("accepted stale box")
		}
		return ctx.OverridePipeline(map[string]any{"Button": map[string]any{"attach": map[string]any{"inner": true}}}) == nil
	})))
	check(res.RegisterCustomAction("Probe", maa.CustomActionFunc(func(ctx *maa.Context, arg *maa.CustomActionArg) bool {
		if arg.CurrentTaskName == "Inner" || arg.CurrentTaskName == "Parent" {
			name := "Child"
			if arg.CurrentTaskName == "Parent" {
				name = "Inner"
			}
			result, err := ctx.RunTask(name)
			return err == nil && result != nil && result.Status.Success()
		}
		if arg.CurrentTaskName != "Button" {
			t.Errorf("stale candidate %s", arg.CurrentTaskName)
			return false
		}
		d := arg.RecognitionDetail
		if d == nil || d.Name != "Button" || d.Algorithm != "And" || len(d.CombinedResult) != 1 || arg.Box != (maa.Rect{100, 100, 20, 30}) || d.Box != arg.Box {
			t.Errorf("invalid sample: %v", d)
			return false
		}
		t.Logf("task=%d outer=%d inner=%d box=%v", arg.TaskID, arg.RecognitionDetail.ID, d.ID, d.Box)
		action, ok := buildActionNode("", "InnerProbe", []byte(`{"index":7}`))
		if !ok {
			return false
		}
		action, ok = innerAction(ctx, arg, action, "Button", d.ID)
		if !ok {
			return false
		}
		result, err := runInput(ctx, d.Box, action)
		if err != nil || result == nil || !result.Success {
			t.Errorf("nested call: %v %v", err, result)
			return false
		}
		node, err := ctx.GetNode("Button")
		if err != nil {
			return false
		}
		t.Logf("inner override in parent: %v", node.Attach)
		actions.Add(1)
		return true
	})))
	nodes := map[string]any{
		"Parent": map[string]any{"action": "Custom", "custom_action": "Probe", "pre_delay": 0, "post_delay": 0},
		"Child":  map[string]any{"next": []string{"Button", "Stale"}, "timeout": 2000, "rate_limit": 10, "pre_delay": 0, "post_delay": 0},
		"Source": map[string]any{"recognition": "And", "all_of": []string{"Read"}},
		"Read":   map[string]any{"recognition": "Custom", "custom_recognition": "Read"},
		"Button": map[string]any{"recognition": "And", "all_of": []string{"Source"}, "action": "Custom", "custom_action": "Probe", "pre_delay": 0, "post_delay": 0},
		"Stale":  map[string]any{"recognition": "DirectHit", "action": "Custom", "custom_action": "Probe", "pre_delay": 0, "post_delay": 0},
	}
	nodes["Inner"] = nodes["Parent"]
	for i, name := range []string{"Child", "Parent"} {
		j, err := task.PostTask(name, nodes)
		check(err)
		if !j.Wait().Success() || actions.Load() != int32(i+1) || reads.Load() != int32(i+1) {
			t.Fatalf("%s: reads=%d actions=%d", name, reads.Load(), actions.Load())
		}
	}
}
