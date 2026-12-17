# Optional accelerator for the station-year regression workflow. Only the
# repeated prediction step changes. Training stays with rmweather/ranger.
load_fast <- local({
  symbol <- NULL
  function(path = NULL) {
    if (!is.null(path)) {
      dll <- dyn.load(normalizePath(path, mustWork = TRUE))
      symbol <<- getNativeSymbolInfo("rf_date_grid", PACKAGE = dll)
    }
    if (is.null(symbol)) stop("Call load_fast(path) before using fast_do_all")
    invisible(symbol)
  }
})

fast_do_all <- function(dp, variables, n_trees, n_samples, n_cores = 2, verbose = FALSE) {
  n <- nrow(dp)
  stopifnot(n > 0L, n <= 366L, n_samples > 0L, n_trees > 0L,
            identical(variables[[1L]], "date_unix"),
            !is.unsorted(dp$date_unix, strictly = TRUE))
  model <- rmweather::rmw_train_model(dp, variables = variables,
                                      n_trees = n_trees, n_cores = n_cores,
                                      verbose = verbose)
  f <- model$forest
  stopifnot(identical(f$treetype, "Regression"), all(f$is.ordered),
            identical(f$independent.variable.names, variables))
  # The project's only factor is ordered weekday, represented by its level ID.
  x <- data.matrix(as.data.frame(dp)[variables])
  sizes <- lengths(f$split.values)
  left <- lapply(f$child.nodeIDs, `[[`, 1L)
  right <- lapply(f$child.nodeIDs, `[[`, 2L)
  stopifnot(length(sizes) == n_trees, all(sizes > 0L),
            identical(lengths(f$split.varIDs), sizes),
            identical(lengths(left), sizes), identical(lengths(right), sizes))
  pred <- .C(load_fast(), as.integer(c(n, ncol(x), n_trees)), as.double(x),
             as.integer(sizes), as.integer(unlist(left, use.names = FALSE)),
             as.integer(unlist(right, use.names = FALSE)),
             as.integer(unlist(f$split.varIDs, use.names = FALSE)),
             as.double(unlist(f$split.values, use.names = FALSE)),
             integer(sum(sizes)), out = double(n * n), status = integer(1L))
  if (pred$status != 0L) stop("Unexpected ranger tree layout")
  # Match rmweather 0.2.63 rmw_normalise_worker: each sample picks a
  # complete donor row excluding date_unix. ranger 0.18.0 predict(seed=NULL)
  # also draws one seed per call, even for deterministic regression.
  draws <- vapply(seq_len(n_samples), function(i) {
    rows <- sample.int(n, n, replace = TRUE)
    runif(1L, 0, .Machine$integer.max)
    rows
  }, integer(n))
  grid <- pred$out / n_trees
  predictions <- matrix(grid[seq_len(n) + (draws - 1L) * n], nrow = n)
  normalised <- data.frame(date = dp$date, value_predict = rowMeans(predictions))
  list(model = model, observations = dp, normalised = normalised,
       n_samples = as.integer(n_samples))
}
