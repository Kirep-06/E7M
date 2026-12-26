package falseaction

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("FalseAction", &FalseAction{})
}
