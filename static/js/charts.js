/* ECharts 统一主题与图表工厂 */
(function () {
  const COLOR = {
    text: "#163550",
    muted: "#7a90ad",
    grid: "rgba(96, 150, 215, 0.10)",
    axis: "rgba(96, 150, 215, 0.22)",
    accent: "#078879",
    blue: "#3875c0",
    green: "#22e0a1",
    yellow: "#ffc861",
    orange: "#ff9f43",
    red: "#ff6b7f",
    purple: "#b37feb",
  };

  const LEVEL_COLORS = {
    优: "#22e0a1",
    良: "#ffd666",
    轻度污染: "#ff9f43",
    中度污染: "#ff6b7f",
    重度污染: "#b37feb",
    严重污染: "#ff4d6d",
  };

  const instances = [];

  function init(element, options) {
    if (!element) return null;
    for(let i=instances.length-1;i>=0;i--){
      const c=instances[i];
      if(c.isDisposed() || !c.getDom().isConnected){c.dispose();instances.splice(i,1);}
    }
    let chart = echarts.getInstanceByDom(element);
    if (!chart) chart = echarts.init(element, null, { renderer: "canvas" });
    if (options) chart.setOption(options, true);
    if (instances.indexOf(chart) === -1) instances.push(chart);
    return chart;
  }

  window.addEventListener("resize", function () {
    instances.forEach(function (chart) {
      if (!chart.isDisposed()) chart.resize();
    });
  });

  function tooltip(extra) {
    return Object.assign(
      {
        trigger: "axis",
        renderMode: "richText",
        confine: true,
        backgroundColor: "rgba(8, 18, 32, 0.96)",
        borderColor: "rgba(96, 150, 215, 0.32)",
        borderWidth: 1,
        padding: [9, 12],
        textStyle: { color: "#dceaff", fontSize: 12 },
        axisPointer: { lineStyle: { color: "rgba(61, 220, 255, 0.4)" } },
      },
      extra || {}
    );
  }

  function baseGrid(extra) {
    return Object.assign({ left: 42, right: 18, top: 34, bottom: 26, containLabel: true }, extra || {});
  }

  function categoryAxis(labels, extra) {
    return Object.assign(
      {
        type: "category",
        data: labels,
        boundaryGap: false,
        axisLine: { lineStyle: { color: COLOR.axis } },
        axisTick: { show: false },
        axisLabel: {
          color: COLOR.muted, fontSize: 10.5, margin: 12, hideOverlap: true,
          interval: labels.length >= 168 ? Math.ceil(labels.length / (10 * 24)) * 24 - 1 : "auto",
          formatter: value => String(value).replace(
            /^\d{4}-(\d{2}-\d{2}) (\d{2}:\d{2})$/, labels.length >= 168 ? "$1" : "$1\n$2"
          ),
        },
        splitLine: { show: false },
      },
      extra || {}
    );
  }

  function valueAxis(name, extra) {
    return Object.assign(
      {
        type: "value",
        name: name || "",
        nameTextStyle: { color: COLOR.muted, fontSize: 10.5, padding: [0, 0, 4, 0] },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLOR.muted, fontSize: 10.5 },
        splitLine: { lineStyle: { color: COLOR.grid, type: "dashed" } },
      },
      extra || {}
    );
  }

  function areaGradient(color) {
    return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      { offset: 0, color: color.replace("rgb", "rgba").replace(")", ",0.28)") },
      { offset: 1, color: color.replace("rgb", "rgba").replace(")", ",0)") },
    ]);
  }

  function makeSeries(item, index, showArea) {
    return {
      name: item.name,
      type: "line",
      smooth: true,
      symbol: "circle",
      symbolSize: 5,
      showSymbol: false,
      lineStyle: { width: 2, color: item.color },
      itemStyle: { color: item.color },
      areaStyle: showArea
        ? {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: hexToRgba(item.color, 0.26) },
              { offset: 1, color: hexToRgba(item.color, 0) },
            ]),
          }
        : undefined,
      emphasis: { focus: "series" },
      data: item.data,
    };
  }

  function hexToRgba(hex, alpha) {
    if (!hex) return "rgba(61,220,255," + alpha + ")";
    if (hex.indexOf("rgb") === 0) return hex;
    let value = hex.replace("#", "");
    if (value.length === 3) {
      value = value.split("").map(function (c) { return c + c; }).join("");
    }
    const number = parseInt(value, 16);
    return "rgba(" + ((number >> 16) & 255) + "," + ((number >> 8) & 255) + "," + (number & 255) + "," + alpha + ")";
  }

  function line(element, config) {
    const series = (config.series || []).map(function (item, index) {
      const showArea = item.area !== undefined ? item.area : config.area !== false && index === 0;
      return makeSeries(item, index, showArea);
    });
    return init(element, {
      color: (config.series || []).map(function (item) { return item.color; }),
      grid: baseGrid(config.grid),
      tooltip: tooltip({ valueFormatter: config.unit ? function (value) { return value + " " + config.unit; } : undefined }),
      legend: config.legend === false ? { show: false } : {
        show: true, top: 0, right: 4, icon: "roundRect", itemWidth: 9, itemHeight: 3,
        textStyle: { color: COLOR.muted, fontSize: 11 },
      },
      xAxis: categoryAxis(config.times || []),
      yAxis: valueAxis(config.unit, config.yAxis),
      series: series,
    });
  }

  function gauge(element, value, color) {
    const safe = Math.max(0, Math.min(500, Number(value) || 0));
    return init(element, {
      series: [
        {
          type: "gauge",
          startAngle: 222,
          endAngle: -42,
          radius: "100%",
          center: ["50%", "56%"],
          min: 0,
          max: 500,
          splitNumber: 5,
          axisLine: { lineStyle: { width: 11, color: [[1, "rgba(90, 140, 200, 0.16)"]] } },
          progress: {
            show: true,
            width: 11,
            roundCap: true,
            itemStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 1, 1, [
                { offset: 0, color: hexToRgba(color, 0.55) },
                { offset: 1, color: color },
              ]),
              shadowColor: hexToRgba(color, 0.5),
              shadowBlur: 14,
            },
          },
          pointer: { show: false },
          axisTick: { show: false },
          splitLine: { length: 7, distance: -13, lineStyle: { color: "rgba(122, 144, 173, 0.28)", width: 1 } },
          axisLabel: { distance: 16, color: "#5f7695", fontSize: 9 },
          detail: {
            offsetCenter: [0, "2%"],
            fontSize: 40,
            fontWeight: 600,
            fontFamily: "Bahnschrift, DIN Alternate, Consolas, sans-serif",
            color: color,
            formatter: function (current) { return Math.round(current); },
          },
          title: {
            offsetCenter: [0, "42%"],
            color: COLOR.muted,
            fontSize: 11,
            letterSpacing: 2,
          },
          data: [{ value: safe, name: "AQI INDEX" }],
        },
      ],
    });
  }

  function bar(element, config) {
    const data = (config.values || []).map(function (value, index) {
      const color = config.colors ? config.colors[index] : config.color || COLOR.accent;
      return {
        value: value,
        itemStyle: {
          borderRadius: [6, 6, 0, 0],
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: color },
            { offset: 1, color: hexToRgba(color, 0.18) },
          ]),
        },
      };
    });
    return init(element, {
      grid: baseGrid({ bottom: 20, top: 24 }),
      tooltip: tooltip({ axisPointer: { type: "shadow" } }),
      xAxis: categoryAxis(config.labels || [], { boundaryGap: true, axisLabel: { color: COLOR.muted, fontSize: 10.5, interval: 0 } }),
      yAxis: valueAxis(config.unit),
      series: [{ type: "bar", barWidth: config.barWidth || 14, data: data }],
    });
  }

  function donut(element, config) {
    return init(element, {
      tooltip: {
        trigger: "item",
        confine: true,
        backgroundColor: "rgba(8, 18, 32, 0.96)",
        borderColor: "rgba(96, 150, 215, 0.32)",
        textStyle: { color: "#dceaff", fontSize: 12 },
        formatter: function (item) {
          return item.name + "：" + item.value + " 小时（" + item.percent + "%）";
        },
      },
      legend: {
        orient: "vertical",
        right: 6,
        top: "middle",
        icon: "circle",
        itemWidth: 7,
        itemHeight: 7,
        itemGap: 11,
        textStyle: { color: COLOR.muted, fontSize: 11 },
      },
      series: [
        {
          type: "pie",
          radius: ["58%", "80%"],
          center: ["38%", "52%"],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: "#0a1424", borderWidth: 3 },
          label: { show: false },
          emphasis: { scale: true, scaleSize: 4 },
          data: (config.data || []).map(function (item) {
            return { name: item.name, value: item.value, itemStyle: { color: item.color } };
          }),
        },
      ],
    });
  }

  function heatmap(element, config) {
    const labels = config.labels || [];
    const data = [];
    (config.values || []).forEach(function (row, rowIndex) {
      row.forEach(function (value, columnIndex) {
        data.push([columnIndex, rowIndex, value === null ? "-" : value]);
      });
    });
    return init(element, {
      grid: { left: 76, right: 26, top: 58, bottom: 62, containLabel: false },
      tooltip: {
        position: "top",
        confine: true,
        backgroundColor: "rgba(8, 18, 32, 0.96)",
        borderColor: "rgba(96, 150, 215, 0.32)",
        textStyle: { color: "#dceaff", fontSize: 12 },
        formatter: function (params) {
          return labels[params.value[1]] + " × " + labels[params.value[0]] + "：<b>" + params.value[2] + "</b>";
        },
      },
      xAxis: {
        type: "category",
        data: labels,
        position: "top",
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLOR.muted, fontSize: 10, interval: 0, rotate: 38 },
        splitArea: { show: false },
      },
      yAxis: {
        type: "category",
        data: labels,
        inverse: true,
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLOR.muted, fontSize: 10, interval: 0 },
      },
      visualMap: {
        min: -1,
        max: 1,
        calculable: false,
        orient: "horizontal",
        left: "center",
        bottom: 4,
        itemWidth: 10,
        itemHeight: 80,
        text: ["正相关", "负相关"],
        textStyle: { color: COLOR.muted, fontSize: 10 },
        inRange: { color: ["#2f6dff", "#173a72", "#0d1b2e", "#2a5c46", "#22e0a1"] },
      },
      series: [
        {
          type: "heatmap",
          data: data,
          label: { show: true, color: "rgba(232, 242, 255, 0.72)", fontSize: 9.5 },
          itemStyle: { borderColor: "rgba(5, 10, 21, 0.9)", borderWidth: 2, borderRadius: 3 },
          emphasis: { itemStyle: { borderColor: "#078879", borderWidth: 1 } },
        },
      ],
    });
  }

  function scatter(element, config) {
    return init(element, {
      grid: baseGrid({ left: 48, right: 22, top: 26, bottom: 34 }),
      tooltip: {
        confine: true,
        backgroundColor: "rgba(8, 18, 32, 0.96)",
        borderColor: "rgba(96, 150, 215, 0.32)",
        textStyle: { color: "#dceaff", fontSize: 12 },
        formatter: function (params) {
          return config.xName + "：" + params.value[0] + "<br/>" + config.yName + "：" + params.value[1] +
            "<br/>AQI：" + params.value[2];
        },
      },
      xAxis: valueAxis(config.xName, { nameLocation: "middle", nameGap: 24, splitLine: { show: false }, axisLine: { show: true, lineStyle: { color: COLOR.axis } } }),
      yAxis: valueAxis(config.yName, { nameLocation: "middle", nameGap: 34 }),
      series: [
        {
          type: "scatter",
          symbolSize: function (value) {
            return Math.max(4, Math.min(14, 4 + value[2] / 40));
          },
          data: (config.points || []).map(function (item) { return [item.x, item.y, item.aqi]; }),
          itemStyle: {
            color: function (params) {
              const aqi = params.value[2];
              if (aqi <= 50) return "rgba(34, 224, 161, 0.65)";
              if (aqi <= 100) return "rgba(255, 214, 102, 0.6)";
              if (aqi <= 150) return "rgba(255, 159, 67, 0.65)";
              return "rgba(255, 107, 127, 0.7)";
            },
          },
        },
      ],
    });
  }

  function forecast(element, config) {
    const actual = config.actual || { times: [], aqi: [] };
    const forecastData = config.forecast || { times: [], aqi: [], low: [], high: [] };
    const times = actual.times.concat(forecastData.times);
    const actualSeries = actual.aqi.concat(new Array(forecastData.aqi.length).fill(null));
    const bridge = actual.aqi.length
      ? new Array(actual.aqi.length - 1).fill(null).concat([actual.aqi[actual.aqi.length - 1]])
      : [];
    const predictSeries = bridge.concat(forecastData.aqi);
    const lowSeries = new Array(actual.aqi.length).fill(null).concat(forecastData.low);
    const bandSeries = new Array(actual.aqi.length).fill(null).concat(
      forecastData.high.map(function (value, index) { return Math.max(0, value - forecastData.low[index]); })
    );
    const lowerBound = new Array(actual.aqi.length).fill(null).concat(forecastData.low);

    return init(element, {
      grid: baseGrid({ left: 44, right: 22, top: 40, bottom: 28 }),
      tooltip: tooltip(),
      legend: {
        top: 0, right: 4, icon: "roundRect", itemWidth: 10, itemHeight: 3,
        textStyle: { color: COLOR.muted, fontSize: 11 },
        data: ["历史 AQI", "预测 AQI"],
      },
      xAxis: categoryAxis(times, {
        axisLabel: {
          color: COLOR.muted, fontSize: 10,
          formatter: function (value) {
            // 时间格式为 “MM-DD HH:MM”，跨天处显示日期，避免只看到 23:00 分不清是哪一天
            return value.slice(6, 11) === "00:00" ? value.slice(0, 5) : value.slice(6, 11);
          },
        },
      }),
      yAxis: valueAxis("AQI", { min: 0 }),
      series: [
        {
          name: "参考下界", type: "line", data: lowerBound, stack: "band", symbol: "none",
          lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 }, tooltip: { show: false },
        },
        {
          name: "参考上界", type: "line", data: bandSeries, stack: "band", symbol: "none",
          lineStyle: { opacity: 0 },
          areaStyle: { color: "rgba(61, 220, 255, 0.14)" },
          tooltip: { show: false },
        },
        {
          name: "历史 AQI", type: "line", data: actualSeries, smooth: true, showSymbol: false,
          lineStyle: { width: 2, color: "#3875c0" },
          itemStyle: { color: "#3875c0" },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: "rgba(77, 141, 255, 0.26)" },
              { offset: 1, color: "rgba(77, 141, 255, 0)" },
            ]),
          },
        },
        {
          name: "预测 AQI", type: "line", data: predictSeries, smooth: true, showSymbol: false,
          lineStyle: { width: 2.2, color: "#078879", type: "dashed" },
          itemStyle: { color: "#078879" },
        },
      ],
    });
  }

  function importance(element, items) {
    const data = (items || []).slice().reverse();
    return init(element, {
      grid: { left: 96, right: 40, top: 10, bottom: 10, containLabel: false },
      tooltip: {
        trigger: "axis",
        renderMode: "richText",
        confine: true,
        axisPointer: { type: "shadow" },
        backgroundColor: "rgba(8, 18, 32, 0.96)",
        borderColor: "rgba(96, 150, 215, 0.32)",
        textStyle: { color: "#dceaff", fontSize: 12 },
        formatter: function (params) { return params[0].name + "：" + params[0].value + "%"; },
      },
      xAxis: { type: "value", show: false, max: function (value) { return value.max * 1.15; } },
      yAxis: {
        type: "category",
        data: data.map(function (item) { return item.name; }),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: COLOR.muted, fontSize: 10.5 },
      },
      series: [
        {
          type: "bar",
          barWidth: 9,
          data: data.map(function (item, index) {
            const ratio = (index + 1) / data.length;
            return {
              value: item.value,
              itemStyle: {
                borderRadius: 6,
                color: new echarts.graphic.LinearGradient(0, 0, 1, 0, [
                  { offset: 0, color: "rgba(61, 220, 255, " + (0.25 + ratio * 0.55) + ")" },
                  { offset: 1, color: "#3875c0" },
                ]),
              },
            };
          }),
          label: {
            show: true, position: "right", color: COLOR.muted, fontSize: 10,
            formatter: function (params) { return params.value + "%"; },
          },
        },
      ],
    });
  }

  function calendar(element, config) {
    const days = config.days || [];
    if (!days.length) return null;
    const values = days.map(function (item) { return [item.date, item.avg]; });
    const dates = days.map(function (item) { return item.date; }).sort();
    return init(element, {
      tooltip: {
        confine: true,
        backgroundColor: "rgba(8, 18, 32, 0.96)",
        borderColor: "rgba(96, 150, 215, 0.32)",
        textStyle: { color: "#dceaff", fontSize: 12 },
        formatter: function (params) {
          return params.value[0] + "<br/>平均 AQI：<b>" + params.value[1] + "</b>";
        },
      },
      visualMap: {
        min: 0, max: 200, show: false,
        inRange: { color: ["#0f3d3a", "#1f8f6f", "#c9e26b", "#ffc861", "#ff9f43", "#ff5f7a"] },
      },
      calendar: {
        top: 34, left: 30, right: 12, bottom: 10,
        range: [dates[0], dates[dates.length - 1]],
        cellSize: ["auto", 15],
        splitLine: { show: false },
        itemStyle: { color: "rgba(90, 140, 200, 0.06)", borderWidth: 1, borderColor: "rgba(5, 10, 21, 0.9)" },
        dayLabel: { color: COLOR.muted, fontSize: 9, nameMap: ["日", "一", "二", "三", "四", "五", "六"] },
        monthLabel: { color: COLOR.muted, fontSize: 10 },
        yearLabel: { show: false },
      },
      series: [{ type: "heatmap", coordinateSystem: "calendar", data: values }],
    });
  }

  function dualAxis(element, config) {
    return init(element, {
      grid: baseGrid({ left: 42, right: 46, top: 36, bottom: 26 }),
      tooltip: tooltip(),
      legend: {
        top: 0, right: 4, icon: "roundRect", itemWidth: 9, itemHeight: 3,
        textStyle: { color: COLOR.muted, fontSize: 11 },
      },
      xAxis: categoryAxis(config.times || []),
      yAxis: [
        valueAxis(config.leftUnit || ""),
        Object.assign(valueAxis(config.rightUnit || ""), {
          splitLine: { show: false },
        }),
      ],
      series: [
        {
          name: config.leftName, type: "line", smooth: true, showSymbol: false,
          data: config.leftData,
          lineStyle: { width: 2, color: "#078879" },
          itemStyle: { color: "#078879" },
          areaStyle: {
            color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: "rgba(61, 220, 255, 0.24)" },
              { offset: 1, color: "rgba(61, 220, 255, 0)" },
            ]),
          },
        },
        {
          name: config.rightName, type: "line", smooth: true, showSymbol: false, yAxisIndex: 1,
          data: config.rightData,
          lineStyle: { width: 2, color: "#ffc861" },
          itemStyle: { color: "#ffc861" },
        },
      ],
    });
  }

  window.Charts = {
    COLOR: COLOR,
    LEVEL_COLORS: LEVEL_COLORS,
    line: line,
    gauge: gauge,
    bar: bar,
    donut: donut,
    heatmap: heatmap,
    scatter: scatter,
    forecast: forecast,
    importance: importance,
    calendar: calendar,
    dualAxis: dualAxis,
    hexToRgba: hexToRgba,
  };
})();
