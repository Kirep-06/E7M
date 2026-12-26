package subtask

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("SubTask", &SubTaskAction{})
}
