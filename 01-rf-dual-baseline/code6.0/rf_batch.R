# Share package startup across groups. Source the original per-group script in
# isolated environments so its fixed seed and station lists reset each time.
cli <- commandArgs(trailingOnly = TRUE)
if (as.character(packageVersion("rmweather")) != "0.2.63" ||
    as.character(packageVersion("ranger")) != "0.18.0") {
  stop("Fast prediction requires rmweather 0.2.63 and ranger 0.18.0")
}
source("rf_fast.R", encoding = "UTF-8")
load_fast(cli[1])
tasks <- read.csv(cli[2], fileEncoding = "UTF-8", colClasses = "character")
for (i in seq_len(nrow(tasks))) {
  task <- tasks[i, ]
  cat("Training", task$input, "\n")
  panel <- new.env(parent = globalenv())
  panel$task_args <- c(task$input, task$output, task$pollutant,
                       dirname(task$output), "FALSE", "2")
  source("weather_analysis.R", local = panel, encoding = "UTF-8")
  cat("FINISHED", i, "\n")
  flush(stdout())
  rm(panel)
}
