/* Evaluate one station-year ranger forest for every target date and donor day.
 * The target date is the only feature that changes along each output column.
 * A date split partitions a contiguous range, so we visit the remaining
 * branches only once for all dates in that range.  Adding whole intervals
 * in tree order preserves ranger's floating-point summation order. */
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT
#endif

typedef struct {
    const int *left, *right, *var, *cut;
    const double *split;
    int n;
} Tree;

static void add_tree(const Tree *t, const double *donor, double *out,
                     int node, int lo, int hi) {
    while (t->left[node]) {
        int j = t->var[node];
        if (j != 0) {
            node = donor[j * t->n] <= t->split[node] ?
                   t->left[node] : t->right[node];
            continue;
        }
        int mid = t->cut[node];
        if (mid >= hi) {
            node = t->left[node];
        } else {
            if (mid > lo) {
                add_tree(t, donor, out, t->left[node], lo, mid);
                lo = mid;
            }
            node = t->right[node];
        }
    }
    double value = t->split[node];
    for (int i = lo; i < hi; i++) out[i] += value;
}

/* R .C interface.  x is n x p with sorted date_unix first.  Node IDs
 * are zero-based within each tree.  The caller supplies zeroed output. */
EXPORT void rf_date_grid(int *dims, double *x, int *sizes, int *left,
                         int *right, int *vars, double *split, int *cuts,
                         double *out, int *status) {
    int n = dims[0], p = dims[1], trees = dims[2], offset = 0;
    *status = 1;
    for (int b = 0; b < trees; b++) {
        int size = sizes[b];
        Tree t = {left + offset, right + offset, vars + offset, cuts + offset,
                  split + offset, n};
        for (int i = 0; i < size; i++) {
            if (!t.left[i] && !t.right[i]) continue;
            if (t.left[i] <= i || t.right[i] <= i || t.left[i] >= size ||
                t.right[i] >= size || t.var[i] < 0 || t.var[i] >= p) return;
            if (t.var[i] != 0) continue;
            int lo = 0, hi = n;
            while (lo < hi) {
                int mid = (lo + hi) / 2;
                if (x[mid] <= t.split[i]) lo = mid + 1;
                else hi = mid;
            }
            cuts[offset + i] = lo;
        }
        for (int k = 0; k < n; k++)
            add_tree(&t, x + k, out + n * k, 0, 0, n);
        offset += size;
    }
    *status = 0;
}
