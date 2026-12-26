package failurecollector

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("FailureCollectorReset", &ResetAction{})
	maaregister.Action("FailureCollectorRunTask", &RunTaskAction{})
	maaregister.Action("FailureCollectorFinish", &FinishAction{})
}
