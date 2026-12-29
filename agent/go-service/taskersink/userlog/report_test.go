package userlog

import (
	"encoding/json"
	"image/png"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestMilestones(t *testing.T) {
	for _, tc := range []struct {
		limit, until uint64
		want         []uint64
	}{
		{1, 1, nil}, {5, 5, []uint64{1, 2, 3, 4}},
		{13, 13, []uint64{2, 3, 4, 6, 7, 8, 10, 11, 12}},
		{100, 100, []uint64{10, 20, 30, 40, 50, 60, 70, 80, 90}},
		{0, 24, []uint64{10, 20}},
	} {
		var m Milestone
		var got []uint64
		for n := uint64(0); n <= tc.until; n++ {
			if m.Reached(n, tc.limit) {
				got = append(got, n)
			}
			if m.Reached(n, tc.limit) {
				t.Fatal("duplicate", n)
			}
		}
		if !reflect.DeepEqual(got, tc.want) {
			t.Errorf("limit %d: %v", tc.limit, got)
		}
	}
	var m Milestone
	if !m.Reached(42, 100) || m.Reached(43, 100) || !m.Reached(99, 100) || m.Reached(100, 100) {
		t.Fatal("skipped thresholds")
	}
}

func TestNetworkClearReached(t *testing.T) {
	for _, name := range []string{"InNetworkClear", "__ScenePrivateNetworkClearReached"} {
		var r recovery
		r.action("SceneWaitNetworkExit", true)
		if r.action("__ScenePrivateRetryGone", false) != nil || r.action(name, true) != nil || !r.network {
			t.Fatalf("%s: premature recovery", name)
		}
		msg := r.action(name, false)
		if len(msg) != 1 || msg[0].Text != Text("online") || r.network || r.action("InNetworkClear", false) != nil || r.action("__ScenePrivateNetworkClearReached", false) != nil {
			t.Fatalf("%s: missing or repeated recovery", name)
		}
	}
}

func TestRecovery(t *testing.T) {
	var nested recovery
	if nested.action("__ScenePrivateLoginNetworkForeground", true) == nil || nested.action("__ScenePrivateRetry", true) != nil ||
		nested.action("__ScenePrivateRetryGone", false) != nil || nested.action("__ScenePrivateDateClose", true) == nil ||
		len(nested.action("__ScenePrivateAnyEnterHomeSuccess", false)) != 2 {
		t.Fatal("nested login recovery")
	}
	var r recovery
	if r.action("SceneWaitNetworkExit", true) == nil || r.action("SceneArenaWaitNetworkExit", true) != nil || r.action("__ScenePrivateRetryGone", false) != nil || !r.network {
		t.Fatal("duplicate or premature recovery")
	}
	if r.action("__ForgeHome", false) == nil || r.network || r.action("InNetworkClear", false) != nil {
		t.Fatal("missing or repeated recovery")
	}
	if r.action("SceneWaitNetworkExit", true) == nil || r.action("InNetworkClear", false) == nil {
		t.Fatal("second interruption lost")
	}
	if r.action("SceneRecoverDateChange", true) == nil || r.action("SceneWaitDateHome", true) != nil || r.action("__ScenePrivateAnyEnterHomeSuccess", false) == nil || r.date {
		t.Fatal("date recovery")
	}
	for _, name := range []string{"OpenGameBlocked", "OpenGameLoginRequired"} {
		if r.action(name, true) == nil || r.action(name, true) != nil {
			t.Fatal("warning deduplication", name)
		}
	}
}

type counter struct{ n int }

func (*counter) Action(string, bool) Message { return nil }
func (r *counter) Finish(name string, ok bool) Message {
	if name != "Leaf" || !ok {
		return nil
	}
	r.n++
	return Message{{Text: "one"}}
}

func TestOwnershipAndSingleExit(t *testing.T) {
	const name = "RootTest"
	RegisterEntry(name, func() Reporter { return &counter{} }, nil)
	defer delete(entries, name)
	s := sink{tasks: map[int64]*run{}}
	start := maa.TaskerTaskDetail{TaskID: 1, Entry: name}
	s.OnTaskerTask(nil, maa.EventStatusStarting, start)
	first := s.tasks[1].business.(*counter)
	child := maa.ContextTaskDetail{TaskID: 2, ContextEventDetail: maa.ContextEventDetail{ParentTaskID: 1}}
	s.OnContextTask(nil, maa.EventStatusStarting, child)
	if s.tasks[2] != s.tasks[1] {
		t.Fatal("wrong root")
	}
	d := maa.NodePipelineNodeDetail{TaskID: 2, Name: "Parent", NodeDetails: json.RawMessage(`{"name":"Leaf"}`)}
	s.OnNodePipelineNode(nil, maa.EventStatusSucceeded, d)
	if first.n != 0 {
		t.Fatal("child settled root")
	}
	s.OnContextTask(nil, maa.EventStatusSucceeded, child)
	d.TaskID = 1
	s.OnNodePipelineNode(nil, maa.EventStatusSucceeded, d)
	s.OnNodePipelineNode(nil, maa.EventStatusSucceeded, d)
	s.OnTaskerTask(nil, maa.EventStatusSucceeded, start)
	if first.n != 1 || len(s.tasks) != 0 {
		t.Fatal("duplicate or retained result")
	}
	s.OnTaskerTask(nil, maa.EventStatusStarting, start)
	s.OnContextTask(nil, maa.EventStatusStarting, child)
	s.OnTaskerTask(nil, maa.EventStatusCancelled, start)
	s.OnNodePipelineNode(nil, maa.EventStatusSucceeded, d)
	if len(s.tasks) != 0 || first.n != 1 {
		t.Fatal("cancel or reuse leaked state")
	}
}

func TestShopIconPaths(t *testing.T) {
	dir := filepath.Join("..", "..", "..", "..", "assets", "resource")
	for _, key := range []string{"book", "medal", "points"} {
		file, err := os.Open(filepath.Join(dir, "userlog", key+".png"))
		if err != nil {
			t.Fatal(err)
		}
		icon, err := png.Decode(file)
		file.Close()
		if err != nil {
			t.Fatal(err)
		}
		_, _, _, corner := icon.At(0, 0).RGBA()
		_, _, _, center := icon.At(icon.Bounds().Dx()/2, icon.Bounds().Dy()/2).RGBA()
		if corner != 0 || center == 0 {
			t.Errorf("%s: expected a transparent background and visible center", key)
		}
		for platform, prefix := range map[string]string{"windows": "", "android": "resource/"} {
			want := prefix + "userlog/" + key + ".png"
			if got := iconPath(dir, platform, key); got != want {
				t.Errorf("%s %s: got %q, want %q", platform, key, got, want)
			}
		}
	}
	if iconPath(t.TempDir(), "windows", "book") != "" || iconPath(dir, "android", "missing") != "" {
		t.Error("unavailable icons must be omitted")
	}
}

func TestFallbackBeforeDispatch(t *testing.T) {
	msg := Message{{Text: "<stage & title>", Icon: "missing"}, {Text: "book ×5"}}
	if got := render(msg); strings.Contains(got, "<stage") || !strings.Contains(got, "book ×5") || strings.Contains(got, "img") {
		t.Fatal(got)
	}
}

func TestPipelineOwner(t *testing.T) {
	d := maa.NodePipelineNodeDetail{Name: "SecretShop"}
	d.Reason = "recognition_timeout"
	if hitName(d, false) != "SecretShop" || hitName(d, true) != "" {
		t.Fatal("wrong timeout owner")
	}
	d.Reason = "action_failed"
	if hitName(d, false) != "" {
		t.Fatal("missing action evidence")
	}
	d.NodeDetails = json.RawMessage(`{"name":"__SecretShopPurchased"}`)
	if hitName(d, true) != "__SecretShopPurchased" {
		t.Fatal("jump back mistaken for parent")
	}
}
