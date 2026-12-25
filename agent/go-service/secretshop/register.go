// Package secretshop compares shelf rows without controlling the shop flow.
package secretshop

import maa "github.com/MaaXYZ/maa-framework-go/v4"

// Register registers the row comparison and price stability checks.
func Register() {
	maa.AgentServerRegisterCustomRecognition("SecretShopRememberRows", &rememberRows{})
	maa.AgentServerRegisterCustomRecognition("SecretShopStableTop", &stableShelf{})
	maa.AgentServerRegisterCustomRecognition("SecretShopStableBottom", &stableShelf{bottom: true})
}
