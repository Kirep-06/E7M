package repeataction

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Action("RepeatUntilFoundAction", &RepeatUntilFoundAction{})
	maaregister.Action("RepeatUntilNotFoundAction", &RepeatUntilNotFoundAction{})
}
