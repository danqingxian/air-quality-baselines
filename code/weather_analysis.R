args <- if (exists("task_args", inherits = FALSE)) task_args else commandArgs(trailingOnly = TRUE)

options(repos = structure(c(CRAN = "http://cran.us.r-project.org")))

library(dplyr)
library(rmweather)
library(ranger)
library(ggplot2)

# ----------------------------------
# 1. 读入参数
# ----------------------------------
input_file_path  <- gsub("\\\\", "/", args[1])
output_file_path <- gsub("\\\\", "/", args[2])
variable_name    <- args[3]
image_output_dir <- gsub("\\\\", "/", args[4])

# [code 修改] 第 5 个参数：是否逐站出图（默认 TRUE，与原程序一致；批量运行时传 FALSE 以节省时间）
make_plots <- if (length(args) >= 5) tolower(args[5]) %in% c("1", "true", "yes", "y") else TRUE
# [code 修改] 第 6 个参数：随机森林使用的 CPU 核数（NA 表示交给 rmweather 默认）
n_cores_arg <- if (length(args) >= 6) suppressWarnings(as.integer(args[6])) else NA
# [code 修改] 收集每个站的模型表现（R² 等）和变量重要性
stats_list <- list()
imp_list   <- list()

# 合法化列名
clean_name <- gsub("[^[:alnum:]_]", "_", variable_name)

# ----------------------------------
# 2. 读入数据并自动识别格式
# ----------------------------------
raw <- read.csv(input_file_path, header = TRUE, stringsAsFactors = FALSE)

# 判断是否存在 Station_Code 列来区分两种格式
has_station <- "Station_Code" %in% names(raw)

if (!has_station) {
  # 格式1：省-日尺度
  data <- raw %>%
    mutate(
      Station_Code   = paste0(Province, "_", "ALL"),
      Station_Name   = Province,
      Station_Number = NA,
      Latitude       = NA,
      Longitude      = NA
    )
} else {
  # 格式2：站点-日尺度
  data <- raw
}

# 统一列名（大小写容错）
data <- data %>%
  rename(
    Province         = Province,
    Station_Code     = Station_Code,
    Station_Name     = Station_Name,
    Station_Number   = Station_Number,
    Latitude         = Latitude,
    Longitude        = Longitude,
    Date             = Date,
    Mean_Pressure    = Mean_Pressure,
    Mean_Humidity    = Mean_Humidity,
    Mean_Temperature = Mean_Temperature,
    Mean_Wind_Speed  = Mean_Wind_Speed,
    Max_Wind_Direction = Max_Wind_Direction,
    v1               = v1,
    value            = all_of(variable_name))

# -------------------------------------------------------
# 3. 数据预处理
# -------------------------------------------------------
data_renamed <- data %>%
  mutate(
    date = as.POSIXct(Date, format = "%Y-%m-%d"),
    across(c(value,
             Mean_Wind_Speed,
             Max_Wind_Direction,
             Mean_Temperature,
             Mean_Pressure,
             Mean_Humidity), as.numeric)
  ) %>%
  rename(
    dm_ws        = Mean_Wind_Speed,
    dm_wd        = Max_Wind_Direction,
    dm_air_temp  = Mean_Temperature,
    dm_atmos_pres = Mean_Pressure,
    dm_rh        = Mean_Humidity
  )

# -------------------------------------------------------
# 4. 按 Station_Code 分组跑 rmweather + 出图
# -------------------------------------------------------
dir.create(image_output_dir, showWarnings = FALSE, recursive = TRUE)

# 只使用真实观测和已配齐的气象要素，防止 rmweather 对缺测特征作中位数填补。
if ("Observed" %in% names(data_renamed)) {
  data_renamed <- filter(data_renamed, as.logical(Observed))
}
data_ready <- data_renamed %>%
  filter(v1 == variable_name, !is.na(date),
         if_all(c(value, dm_ws, dm_wd, dm_air_temp, dm_atmos_pres, dm_rh), is.finite))

# 逐站处理
result_per_station <- data_ready %>%
  split(.$Station_Code) %>%          # 按原始站号分组
  purrr::map_df(function(df_one) {
    st <- unique(df_one$Station_Code)  # 记录原始站号

    if (nrow(df_one) < 100) {
      warning(paste("Skip station", st, "due to insufficient data"))
      return(NULL)
    }
    # rmw_prepare_data 已开始随机划分训练集，必须在每站划分前重置种子。
    set.seed(42)
    dp <- rmw_prepare_data(df_one, na.rm = TRUE)

    # 建模（打开进度条）
    do_args <- list(
      dp,
      variables = c(
          "date_unix",
          "day_julian",
          "weekday",
          "dm_ws",
          "dm_wd",
          "dm_air_temp",
          "dm_atmos_pres",
          "dm_rh"),
      n_trees   = 300,
      n_samples = 300,
      verbose   = !exists("fast_do_all", mode = "function")
    )
    if (!is.na(n_cores_arg) && "n_cores" %in% names(formals(rmw_do_all))) {
      do_args$n_cores <- n_cores_arg
    }
    engine <- if (exists("fast_do_all", mode = "function")) fast_do_all else rmw_do_all
    ln <- do.call(engine, do_args)

    # [code 修改] 记录模型表现：袋外(OOB) 指标 + 测试集 R²/RMSE/MAE
    ms <- tryCatch(as.data.frame(rmw_model_statistics(ln$model)), error = function(e) NULL)
    ts <- tryCatch(rmw_predict_the_test_set(model = ln$model, df = ln$observations),
                   error = function(e) NULL)
    test_r2 <- NA; test_cor_r2 <- NA; test_rmse <- NA; test_mae <- NA; n_test <- NA
    if (!is.null(ts)) {
      ok <- is.finite(ts$value) & is.finite(ts$value_predict)
      o <- ts$value[ok]; p <- ts$value_predict[ok]
      n_test <- length(o)
      if (n_test > 2) {
        test_r2     <- 1 - sum((o - p)^2) / sum((o - mean(o))^2)
        test_cor_r2 <- cor(o, p)^2
        test_rmse   <- sqrt(mean((o - p)^2))
        test_mae    <- mean(abs(o - p))
      }
    }
    row <- data.frame(
      Station_Code   = st,
      n_obs          = nrow(dp),
      n_train        = if ("set" %in% names(dp)) sum(dp$set == "training") else NA,
      n_test         = n_test,
      test_r_squared = test_r2,
      test_cor_r2    = test_cor_r2,
      test_rmse      = test_rmse,
      test_mae       = test_mae,
      stringsAsFactors = FALSE
    )
    if (!is.null(ms) && nrow(ms) > 0) {
      ms <- ms[1, sapply(ms, is.atomic), drop = FALSE]
      names(ms) <- paste0("oob_", names(ms))
      row <- cbind(row, ms)
    }
    stats_list[[length(stats_list) + 1]] <<- row
    imp <- tryCatch(as.data.frame(rmw_model_importance(ln$model)), error = function(e) NULL)
    if (!is.null(imp) && nrow(imp) > 0) {
      imp <- imp[, sapply(imp, is.atomic), drop = FALSE]
      imp$Station_Code <- st
      imp_list[[length(imp_list) + 1]] <<- imp
    }

    # [code 修改] 只有 make_plots 为 TRUE 时才逐站出图
    if (make_plots) {
      # 出图（文件名里带站号）
      st_safe <- gsub("[^[:alnum:]_]", "_", st)  # 避免特殊字符
      prefix  <- file.path(image_output_dir, st_safe)

      p <- ln$model %>% rmw_model_importance() %>% rmw_plot_importance()
      png(paste0(prefix, "_importance_plot.png"), 800, 600, type = "cairo")
      print(p)      # 关键！
      dev.off()

      # 1. test_prediction
      png(paste0(prefix, "_test_prediction.png"), 800, 600, type = "cairo")
      print(
        rmw_predict_the_test_set(model = ln$model, df = ln$observations) %>%
          rmw_plot_test_prediction()
      )
      dev.off()

      # 2. normalised_trend
      png(paste0(prefix, "_normalised_trend.png"), 800, 600, type = "cairo")
      print(rmw_plot_normalised(ln$normalised))
      dev.off()

      # 3. partial_dependencies
      png(paste0(prefix, "_partial_dependencies.png"), 800, 600, type = "cairo")
      print(
        rmw_partial_dependencies(model = ln$model, df = ln$observations, variable = NA) %>%
          filter(variable != "date_unix") %>%
          rmw_plot_partial_dependencies()
      )
      dev.off()

      png(paste0(prefix, "_observation_prediction_trend.png"), 800, 600, type = "cairo")
      d3 <- merge(dp, ln$normalised)
      p  <- ggplot(d3, aes(x = date)) +
              geom_point(aes(y = value), color = "red") +
              geom_line(aes(y = value_predict), color = "cyan")
      print(p)
      dev.off()

    }

    # 合并结果并带上站号
    out <- dp %>%
      left_join(ln$normalised, by = "date") %>%
      mutate(Station_Code = st)

    return(out)
  },
  .id = "Station_Code"
)

# -------------------------------------------------------
# 5. 整理字段并写出 CSV
# -------------------------------------------------------
output_data <- result_per_station %>%
  mutate(
    year  = as.numeric(format(date, "%Y")),
    month = as.numeric(format(date, "%m")),
    day   = as.numeric(format(date, "%d")),
    hour  = 0,
    weekday    = as.numeric(format(date, "%w")),
    dayofyear  = as.numeric(format(date, "%j")),
    human_effect  = value_predict,
    natural_effect = value - value_predict
  ) %>%
  select(
    Station_Code, Station_Name, Station_Number,
    Latitude, Longitude, Province,
    Date = date,
    Mean_Pressure = dm_atmos_pres,
    Mean_Humidity = dm_rh,
    Mean_Temperature = dm_air_temp,
    Mean_Wind_Speed  = dm_ws,
    Max_Wind_Direction = dm_wd,
    !!sym(clean_name) := value,
    v1, date, year, month, day, hour, weekday, dayofyear,
    human_effect, natural_effect
  )

write.csv(output_data, file = output_file_path, row.names = FALSE)

# [code 修改] 写出模型表现和变量重要性
out_dir <- dirname(output_file_path)
bind_rows_safe <- function(lst) {
  if (length(lst) == 0) return(data.frame())
  dplyr::bind_rows(lst)
}
write.csv(bind_rows_safe(stats_list), file.path(out_dir, "model_statistics.csv"), row.names = FALSE)
write.csv(bind_rows_safe(imp_list),   file.path(out_dir, "model_importance.csv"), row.names = FALSE)
