#include <cstdio>

int initialized[64] = {7};
char zero_filled[8192];
const char message[] = "Bloaty section accounting fixture";

template <class A, class B>
__attribute__((noinline)) long combine(A a, B b) { return a + b; }

extern "C" int fixture_value(int n) {
    zero_filled[n % sizeof(zero_filled)] = static_cast<char>(n);
    return combine<int, long>(initialized[n % 64], n);
}

int main() {
    std::puts(message);
    return fixture_value(0) == 7 ? 0 : 1;
}
