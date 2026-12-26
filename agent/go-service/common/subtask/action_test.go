package subtask

import (
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestMalformedLaunchStopsBeforeChildren(t *testing.T) {
	arg := &maa.CustomActionArg{
		TaskID: 10, CurrentTaskName: "OpenGameToHome", CustomActionName: "SubTask",
		CustomActionParam: `{"sub":"OpenGame"}`,
	}
	// The decoder must fail before trying to resolve or run either child,
	// even if there is no usable context for the feedback listener.
	if (&SubTaskAction{}).Run(nil, arg) {
		t.Fatal("invalid launch parameters reported success")
	}
}
