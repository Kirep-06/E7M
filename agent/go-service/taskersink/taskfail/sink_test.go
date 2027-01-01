package taskfail

import (
	"encoding/json"
	"fmt"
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
		wantFailed                      bool
	}{
		{"adb", launch, "adb", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 42, true},
		{"native", launch, "native_android", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 42, true},
		{"different entry", "CloseGame", "adb", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 0, false},
		{"unsupported", launch, "playcover", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 0, false},
		{"unknown", launch, "", "action_failed", maa.EventStatusFailed, maa.StatusFailure, 0, false},
		{"cancelled status", launch, "adb", "action_failed", maa.EventStatusFailed, maa.StatusCancelled, 0, false},
		{"cancelled reason", launch, "adb", "cancelled", maa.EventStatusFailed, maa.StatusFailure, 0, false},
		{"cancelled event", launch, "adb", "cancelled", maa.EventStatusCancelled, maa.StatusCancelled, 0, false},
		{"success", launch, "adb", "completed", maa.EventStatusSucceeded, maa.StatusSuccess, 0, false},
		{"conflict", launch, "adb", "action_failed", maa.EventStatusSucceeded, maa.StatusFailure, 0, false},
		{"timeout", launch, "adb", "recognition_timeout", maa.EventStatusFailed, maa.StatusFailure, 0, true},
		{"missing reason", launch, "adb", "", maa.EventStatusFailed, maa.StatusFailure, 0, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := &sink{roots: make(map[int64]root)}
			arg, err := launchError()
			s.consume(maa.EventStatusStarting, maa.TaskerTaskDetail{TaskID: arg.TaskID, Entry: launch}, tc.controller)
			s.record(arg, err, func(string) (*maa.Node, error) { return &maa.Node{}, nil }, firstHit)
			d := maa.TaskerTaskDetail{TaskID: arg.TaskID, Entry: tc.entry, Reason: tc.reason, Status: tc.status}
			if got, failed := s.consume(tc.event, d, tc.controller); got != tc.want || failed != tc.wantFailed || len(s.roots) != 0 {
				t.Fatalf("got (%d, %t), want (%d, %t), roots %v", got, failed, tc.want, tc.wantFailed, s.roots)
			}
			if got, failed := s.consume(tc.event, d, tc.controller); got != 0 || failed {
				t.Fatal("terminal event consumed twice")
			}
		})
	}
}

func TestBusinessTaskFeedback(t *testing.T) {
	for _, entry := range []string{"MailboxClaimAll", "ForestStart", "DailyFreeSummon", "DimensionalExplorationStart", "ShopEnergy", "EquipmentEnhanceStart", "ArenaNpcStart", "ArenaPvpStart"} {
		for _, controller := range []string{"adb", "native_android"} {
			for _, tc := range []struct {
				reason string
				event  maa.EventStatus
				status maa.Status
				want   bool
			}{
				{"action_failed", maa.EventStatusFailed, maa.StatusFailure, true},
				{"recognition_timeout", maa.EventStatusFailed, maa.StatusFailure, true},
				{"cancelled", maa.EventStatusFailed, maa.StatusFailure, false},
				{"action_failed", maa.EventStatusFailed, maa.StatusCancelled, false},
				{"completed", maa.EventStatusSucceeded, maa.StatusSuccess, false},
			} {
				t.Run(fmt.Sprintf("%s/%s/%s/%v", entry, controller, tc.reason, tc.status), func(t *testing.T) {
					s := &sink{roots: make(map[int64]root)}
					d := maa.TaskerTaskDetail{TaskID: 1, Entry: entry}
					s.consume(maa.EventStatusStarting, d, controller)
					d.Status, d.Reason = tc.status, tc.reason
					if id, hint := s.consume(tc.event, d, controller); id != 0 || hint != tc.want {
						t.Fatalf("got (%d, %t), want (0, %t)", id, hint, tc.want)
					}
					d.Status, d.Reason = maa.StatusFailure, "action_failed"
					if _, hint := s.consume(maa.EventStatusFailed, d, controller); hint {
						t.Fatal("late failure triggered feedback after a terminal event")
					}
				})
			}
		}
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
	if got, _ := s.consume(maa.EventStatusFailed, d, "adb"); got != 0 || len(s.roots) != 0 {
		t.Fatal("accepted untrusted evidence")
	}
	s.consume(maa.EventStatusStarting, d, "adb")
	s.record(arg, fmt.Errorf("parse SubTask params: %w", err), lookup, firstHit)
	other := d
	other.TaskID++
	if got, _ := s.consume(maa.EventStatusFailed, other, "adb"); got != 0 {
		t.Fatal("wrong task consumed evidence")
	}
	if got, _ := s.consume(maa.EventStatusFailed, d, "adb"); got != arg.RecognitionDetail.ID {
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
		if got, failed := s.consume(maa.EventStatusFailed, d, "adb"); got != 0 || failed != (entry == "SecretShopStart") {
			t.Errorf("unexpected feedback for %s: (%d, %t)", entry, got, failed)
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

func TestManualActionFeedback(t *testing.T) {
	defer Clear()
	for _, controller := range []string{"adb", "native_android"} {
		for _, c := range []struct {
			entry, node string
			wantHint    bool
		}{
			{"DailyFreeSummon", "__SummonSetup", false},
			{"DailyFreeSummon", "__SummonWishPrompt", false},
			{"EpisodePushStart", "EpisodeTutorialStop", false},
			{"EpisodePushStart", "SceneSkipTutorial", true},
			{"DailyFreeSummon", "EpisodeTutorialStop", true},
			{"EpisodePushStart", "__SummonSetup", true},
			{"DailyFreeSummon", "__SummonDraw", true},
		} {
			d := maa.TaskerTaskDetail{TaskID: 42, Entry: c.entry, Status: maa.StatusFailure, Reason: "action_failed"}
			active.consume(maa.EventStatusStarting, d, controller)
			ManualActionReported(d.TaskID, c.node)
			if _, hint := active.consume(maa.EventStatusFailed, d, controller); hint != c.wantHint {
				t.Errorf("%s %s %s: hint=%t", controller, c.entry, c.node, hint)
			}
			active.consume(maa.EventStatusStarting, d, controller)
			if _, hint := active.consume(maa.EventStatusFailed, d, controller); !hint {
				t.Fatal("suppressed next run")
			}
		}
	}
}

func TestLoginConsumesOnlyThisRun(t *testing.T) {
	defer Clear()
	login := maa.TaskerTaskDetail{TaskID: 42, Entry: "DailyFreeSummon", Status: maa.StatusFailure, Reason: "action_failed"}
	other := login
	other.TaskID++
	for _, d := range []maa.TaskerTaskDetail{login, other} {
		active.consume(maa.EventStatusStarting, d, "adb")
	}
	LoginReported(login.TaskID)
	if _, failed := active.consume(maa.EventStatusFailed, login, "adb"); failed {
		t.Fatal("second login hint")
	}
	if _, failed := active.consume(maa.EventStatusFailed, other, "adb"); !failed {
		t.Fatal("lost unrelated failure")
	}
	active.consume(maa.EventStatusStarting, login, "adb")
	if _, failed := active.consume(maa.EventStatusFailed, login, "adb"); !failed {
		t.Fatal("suppressed next run")
	}
}
