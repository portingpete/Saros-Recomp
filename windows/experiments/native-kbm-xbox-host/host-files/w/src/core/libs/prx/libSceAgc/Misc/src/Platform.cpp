#include "prx/libSceAgc/Misc/include/Platform.hpp"
#include "prx/libSceAgc/Command/include/Packet.hpp"

#include <cstdint>
#include <cstddef>
#include <cstdlib>
#include "SceTypes.hpp"
#include "prx/libc/include/General.hpp"

extern "C" {

int APS5_VABI sceAgcGetIsTrinityMode(bool* isTrinityMode) {
    Agc::Command::CheckAddress(reinterpret_cast<std::uintptr_t>(isTrinityMode), alignof(bool), __func__);
    static const bool trinity = [] {
        const char* v = std::getenv("KYTY_TRINITY");
        return v != nullptr && v[0] == '1';
    }();
    Agc::Command::Require(GuestCopyOut_nid_no_patch(isTrinityMode, &trinity, sizeof(trinity)), __func__, "destination pointer is not writable");
    return 0;
}

}
