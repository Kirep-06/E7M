package notmatched

import "e7m/agent/go-service/pkg/maaregister"

func Register() {
	maaregister.Recognition("NotMatched", &Recognition{})
}
