/* Chances of the poker bets in backend/casino.py (CARD_CHANCES): five cards from one deck,
 * two swaps with the best possible play, swapped cards do not come back.
 *
 *   cc -O2 -o poker-odds poker-odds.c -lm && ./poker-odds <target number> [samples]
 *
 * Every hand is solved for both swaps as if the cards thrown away in the first swap could
 * come back in the second. A simulation then measures how much the real deck differs. */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static const char *NAMES[] = {"high_card","pair","two_pairs","three","straight","flush","full_house","four",
  "straight_flush","royal_flush","pair:","two_pairs:","three:","straight:","flush:","full_house:","four:",
  "straight_flush:","royal_flush:",
  "high_card:7","high_card:8","high_card:9","high_card:10","high_card:jack","high_card:queen","high_card:king","high_card:ace"};
static int C[60][7], target;
static double *S[6], *V;
static int idx(const int *c, int n) { int r = 0; for (int i = 0; i < n; i++) r += C[c[i]][i + 1]; return r; }
/* cards are rank*4+suit, rank 0 is a 2 and 12 an ace */
static int hit(const int *h) {
  int n[13] = {0}, two = 0, three = 0, four = 0, flush = 1, top = -1;
  for (int i = 0; i < 5; i++) { n[h[i] / 4]++; if (h[i] % 4 != h[0] % 4) flush = 0; }
  for (int r = 0; r < 13; r++) { two += n[r] == 2; three += n[r] == 3; four += n[r] == 4; }
  if (!two && !three && !four) {
    for (int r = 4; r < 13; r++) if (n[r] && n[r-1] && n[r-2] && n[r-3] && n[r-4]) top = r;
    if (n[12] && n[0] && n[1] && n[2] && n[3]) top = 3;
  }
  int first = h[0] % 4 == 0, plain = !flush && top < 0;
  switch (target) {
    case 0: return plain && !two && !three && !four;
    case 1: return two == 1 && !three;             case 10: return two == 1 && !three && n[3] == 2;
    case 2: return two == 2;                       case 11: return n[3] == 2 && n[7] == 2;
    case 3: return three && !two;                  case 12: return n[3] == 3 && !two;
    case 4: return top >= 0 && !flush;             case 13: return top == 7 && !flush;
    case 5: return flush;                          case 14: return flush && first;
    case 6: return three && two;                   case 15: return three && two && n[3] >= 2 && n[7] >= 2;
    case 7: return four;                           case 16: return n[3] == 4;
    case 8: return flush && top >= 0;              case 17: return flush && top >= 0 && first;
    case 9: return flush && top == 12;             case 18: return flush && top == 12 && first;
  }
  if (target >= 19) return plain && !two && !three && !four && h[4] / 4 == target - 14;
  return 0;
}
static void tables(const double *f) {
  for (int k = 0; k < 6; k++) memset(S[k], 0, sizeof(double) * C[52][k]);
  int h[5], c[5], at = 0;
  for (h[4] = 4; h[4] < 52; h[4]++) for (h[3] = 3; h[3] < h[4]; h[3]++) for (h[2] = 2; h[2] < h[3]; h[2]++)
    for (h[1] = 1; h[1] < h[2]; h[1]++) for (h[0] = 0; h[0] < h[1]; h[0]++, at++) {
      if (f[at] == 0) continue;
      for (int m = 0; m < 32; m++) { int n = 0; for (int i = 0; i < 5; i++) if (m >> i & 1) c[n++] = h[i]; S[n][idx(c, n)] += f[at]; }
    }
}
/* best keep of a sorted hand; dead = other cards that cannot be drawn */
static double best(const int *h, const int *dead, int nd, int *keep) {
  double top = -1;
  for (int m = 0; m < 32; m++) {
    int k[5], o[10], nk = 0, no = 0, all[10];
    for (int i = 0; i < 5; i++) if (m >> i & 1) k[nk++] = h[i]; else o[no++] = h[i];
    for (int i = 0; i < nd; i++) o[no++] = dead[i];
    double sum = 0; int n = 5 - nk;
    for (int t = 0; t < 1 << no; t++) {
      int bits = __builtin_popcount(t); if (bits > n) continue;
      int a = nk; memcpy(all, k, sizeof k);
      for (int i = 0; i < no; i++) if (t >> i & 1) { int x = o[i], j = a++; while (j && all[j-1] > x) { all[j] = all[j-1]; j--; } all[j] = x; }
      sum += (bits & 1 ? -1 : 1) * S[a][idx(all, a)];
    }
    sum /= C[47 - nd][n];
    if (sum > top + 1e-13) { top = sum; if (keep) *keep = m; }
  }
  return top;
}
static double solve(double *out) {
  int h[5], at = 0; double sum = 0;
  for (h[4] = 4; h[4] < 52; h[4]++) for (h[3] = 3; h[3] < h[4]; h[3]++) for (h[2] = 2; h[2] < h[3]; h[2]++)
    for (h[1] = 1; h[1] < h[2]; h[1]++) for (h[0] = 0; h[0] < h[1]; h[0]++, at++) sum += out[at] = best(h, 0, 0, 0);
  return sum / C[52][5];
}
static uint64_t seed;
static uint32_t rnd(uint32_t n) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (uint32_t)((seed >> 32) * n >> 32); }
static void sort5(int *h) { for (int i = 1; i < 5; i++) for (int j = i; j && h[j-1] > h[j]; j--) { int x = h[j]; h[j] = h[j-1]; h[j-1] = x; } }
int main(int argc, char **argv) {
  target = atoi(argv[1]); int samples = argc > 2 ? atoi(argv[2]) : 300000; seed = 88172645463325252ULL + target * 7919;
  for (int n = 0; n < 60; n++) for (int k = 0; k < 7; k++) C[n][k] = k == 0 ? 1 : n == 0 ? 0 : C[n-1][k-1] + C[n-1][k];
  for (int k = 0; k < 6; k++) S[k] = malloc(sizeof(double) * C[52][k]);
  double *f = malloc(sizeof(double) * C[52][5]), *first = malloc(sizeof(double) * C[52][5]); V = malloc(sizeof(double) * C[52][5]);
  int h[5], at = 0; double dealt = 0;
  for (h[4] = 4; h[4] < 52; h[4]++) for (h[3] = 3; h[3] < h[4]; h[3]++) for (h[2] = 2; h[2] < h[3]; h[2]++)
    for (h[1] = 1; h[1] < h[2]; h[1]++) for (h[0] = 0; h[0] < h[1]; h[0]++, at++) dealt += f[at] = hit(h);
  tables(f); solve(V); tables(V); double value = solve(first);
  /* play real decks: first swap by the tables, second swap solved exactly */
  int *deck = malloc(sizeof(int) * samples * 15);  /* hand after the first swap, dead cards, count */
  for (int s = 0; s < samples; s++) {
    int d[52], *r = deck + s * 15, keep = 0, n = 5, nd = 0; for (int i = 0; i < 52; i++) d[i] = i;
    for (int i = 0; i < 10; i++) { int j = i + rnd(52 - i), x = d[i]; d[i] = d[j]; d[j] = x; }
    sort5(d); best(d, 0, 0, &keep);
    for (int i = 0; i < 5; i++) if (keep >> i & 1) r[i] = d[i]; else { r[5 + nd++] = d[i]; r[i] = d[n++]; }
    sort5(r); r[14] = nd;
  }
  tables(f); double sum = 0, square = 0;
  for (int s = 0; s < samples; s++) { int *r = deck + s * 15; double x = best(r, r + 5, r[14], 0) - V[idx(r, 5)]; sum += x; square += x * x; }
  double mean = sum / samples, error = sqrt((square / samples - mean * mean) / samples);
  printf("%-16s dealt %.8f  tables %.8f  real %.8f +- %.8f (%.2f%%)\n", NAMES[target], dealt / C[52][5], value, value + mean, error, 100 * error / (value + mean));
  return 0;
}
