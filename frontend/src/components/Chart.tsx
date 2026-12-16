import * as echarts from 'echarts'
import { useEffect, useRef } from 'react'

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

export default function Chart({
  option,
  height = 240,
}: {
  option: echarts.EChartsOption
  height?: number
}) {
  const ref = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    if (!ref.current) return
    const chart = echarts.init(ref.current)
    chartRef.current = chart
    const ro = new ResizeObserver(() => chart.resize())
    ro.observe(ref.current)
    return () => {
      ro.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const ink = cssVar('--ink') || '#2f3437'
    const sub = cssVar('--sub') || '#73726e'
    const line = cssVar('--line') || '#e6e4df'
    chart.setOption(
      {
        textStyle: { color: sub, fontFamily: 'inherit', fontSize: 11 },
        grid: { left: 40, right: 16, top: 24, bottom: 28, containLabel: true },
        tooltip: {
          trigger: 'axis',
          backgroundColor: cssVar('--surface'),
          borderColor: line,
          textStyle: { color: ink, fontSize: 12 },
        },
        ...option,
      } as echarts.EChartsOption,
      true,
    )
  }, [option])

  useEffect(() => {
    const onTheme = () => {
      const chart = chartRef.current
      if (!chart) return
      chart.dispose()
      if (ref.current) {
        const fresh = echarts.init(ref.current)
        chartRef.current = fresh
        fresh.setOption(option as echarts.EChartsOption, true)
      }
    }
    window.addEventListener('zb-theme-change', onTheme)
    return () => window.removeEventListener('zb-theme-change', onTheme)
  }, [option])

  return <div ref={ref} style={{ width: '100%', height }} />
}
