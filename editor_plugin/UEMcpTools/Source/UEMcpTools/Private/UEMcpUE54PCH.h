#pragma once

// The UE 5.4 allocator checks this Clang feature probe when the ASan header is present.
#if defined(_MSC_VER) && !defined(__clang__) && !defined(__has_feature)
#define __has_feature(Feature) 0
#endif

#include "CoreMinimal.h"
