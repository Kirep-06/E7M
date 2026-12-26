package taskfail

import (
	"encoding/json"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func firstHit(string) (uint64, error) { return 1, nil }

func launchError() (*maa.CustomActionArg, error) {
	arg := &maa.CustomActionArg{
		TaskID: 10, CurrentTaskName: launch, CustomActionName: "SubTask",
		CustomActionParam: `{"sub":"OpenGame"}`, RecognitionDetail: &maa.RecognitionDetail{ID: 42, Name: launch},
	}
	var params struct {
		Sub []string `json:"sub"`
	}
	return arg, json.Unmarshal([]byte(arg.CustomActionParam), &params)
}

func TestConsumeOnce(t *testing.T) {
	for _, tc := range []struct {
		name, entry, controller, reason string
		event                           maa.EventStatus
		status                          maa.Status
		want                            int64
	}{
		{"adb", launch, "adb", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 42},
		{"native", launch, "native_android", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 42},
		{"different entry", "CloseGame", "adb", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 0},
		{"unsupported", launch, "playcover", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 0},
		{"unknown", launch, "", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 0},
		{"cancelled status", launch, "adb", "action_failed", maa.EventStatusFailed, maa.StatusCancelled, 0},
		{"cancelled reason", launch, "adb", "cancelled", maa.EventStatusFailed, maa.StatusFailure, 0},
		{"cancelled event", launch, "adb", "cancelled", maa.EventStatusCancelled, maa.StatusCancelled, 0},
		{"success", launch, "adb", "completed", maa.EventStatusSucceeded, maa.StatusSuccess, 0},
		{"conflict", launch, "adb", "action_failed", maa.EventStatusSucceeded, maa.StatusFailure, 0},
		{"timeout", launch, "adb", "recognition_timeout", maa.EventStatusFailed, maa.StatusFailure, 0},
		{"missing reason", launch, "adb", "", maa.EventStatusFailed, maa.StatusFailure, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := &sink{roots: make(map[int64]root)}
			arg, err := launchError()
			s.consume(maa.EventStatusStarting, maa.TaskerTaskDetail{TaskID: arg.TaskID, Entry: launch}, tc.controller)
			s.record(arg, err, func(string) (*maa.Node, error) { return &maa.Node{}, nil }, firstHit)
			d := maa.TaskerTaskDetail{TaskID: arg.TaskID, Entry: tc.entry, Reason: tc.reason, Status: tc.status}
			if got := s.consume(tc.event, d, tc.controller); got != tc.want || len(s.roots) != 0 {
				t.Fatalf("got %d, want %d, roots %v", got, tc.want, s.roots)
			}
			if s.consume(tc.event, d, tc.controller) != 0 {
				t.Fatal("terminal event consumed twice")
			}
		})
	}
}

func TestAttribution(t *testing.T) {
	s := &sink{roots: make(map[int64]root)}
	arg, err := launchError()
	d := maa.TaskerTaskDetail{TaskID: arg.TaskID, Entry: launch, Status: maa.StatusFailure, Reason: "action_failed"}
	lookup := func(string) (*maa.Node, error) { return &maa.Node{}, nil }
	s.record(arg, err, lookup, firstHit)
	if len(s.roots) != 0 {
		t.Fatal("accepted without a root task")
	}
	s.consume(maa.EventStatusStarting, d, "adb")
	s.record(arg, &json.SyntaxError{}, lookup, firstHit)
	s.record(arg, nil, lookup, firstHit)
	s.record(arg, err, func(string) (*maa.Node, error) {
		return &maa.Node{OnError: []maa.NextItem{{}}}, nil
	}, firstHit)
	s.record(arg, err, func(string) (*maa.Node, error) {
		repeat := uint64(2)
		return &maa.Node{Repeat: &repeat}, nil
	}, firstHit)
	s.record(arg, err, lookup, func(string) (uint64, error) { return 2, nil })
	child := *arg
	child.TaskID++
	s.record(&child, err, lookup, firstHit)
	child = *arg
	child.CurrentTaskName = "OpenGame"
	s.record(&child, err, lookup, firstHit)
	child = *arg
	child.CustomActionName = "_GO_SERVICE_FOCUS_"
	s.record(&child, err, lookup, firstHit)
	if s.consume(maa.EventStatusFailed, d, "adb") != 0 || len(s.roots) != 0 {
		t.Fatal("accepted untrusted evidence")
	}
	s.consume(maa.EventStatusStarting, d, "adb")
	s.record(arg, err, lookup, firstHit)
	other := d
	other.TaskID++
	if s.consume(maa.EventStatusFailed, other, "adb") != 0 {
		t.Fatal("wrong task consumed evidence")
	}
	if s.consume(maa.EventStatusFailed, d, "adb") != arg.RecognitionDetail.ID {
		t.Fatal("root evidence lost")
	}
}
func TestUnrelatedRoots(t *testing.T) {
	s := &sink{roots: make(map[int64]root)}
	arg, err := launchError()
	for _, entry := range []string{"MaaTaskerPostStop", "_GO_SERVICE_FOCUS_", "SceneEnterMailbox", "SecretShopStart"} {
		d := maa.TaskerTaskDetail{TaskID: arg.TaskID, Entry: entry, Status: maa.StatusFailure, Reason: "action_failed"}
		s.consume(maa.EventStatusStarting, d, "adb")
		s.record(arg, err, func(string) (*maa.Node, error) { return &maa.Node{}, nil }, firstHit)
		if s.consume(maa.EventStatusFailed, d, "adb") != 0 {
			t.Errorf("attributed child error to %s", entry)
		}
	}
}

func TestClearSession(t *testing.T) {
	active.consume(maa.EventStatusStarting, maa.TaskerTaskDetail{TaskID: 10, Entry: launch}, "adb")
	arg, err := launchError()
	active.record(arg, err, func(string) (*maa.Node, error) { return &maa.Node{}, nil }, firstHit)
	Clear()
	if len(active.roots) != 0 {
		t.Fatal("incomplete task survived session end")
	}
}
