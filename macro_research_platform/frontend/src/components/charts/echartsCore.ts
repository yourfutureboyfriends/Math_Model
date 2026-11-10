// The ECharts build the platform uses: every chart type and component it draws, registered once. Import `echarts` from
// here (not 'echarts/core') so the registrations have run.
import * as echarts from 'echarts/core';
import { BarChart, CandlestickChart, CustomChart, EffectScatterChart, GaugeChart, GraphChart, HeatmapChart, LineChart, LinesChart, MapChart, PieChart, ScatterChart, TreemapChart } from 'echarts/charts';
import {
  AxisPointerComponent, BrushComponent, DataZoomComponent, GeoComponent, GraphicComponent, GridComponent, LegendComponent, MarkAreaComponent,
  MarkLineComponent, MarkPointComponent, TitleComponent, ToolboxComponent, TooltipComponent, VisualMapComponent,
} from 'echarts/components';
import { LabelLayout } from 'echarts/features';
import { CanvasRenderer, SVGRenderer } from 'echarts/renderers';

echarts.use([LineChart, BarChart, ScatterChart, HeatmapChart, CandlestickChart, PieChart, GaugeChart, CustomChart, TreemapChart, GraphChart, LinesChart, EffectScatterChart, MapChart, GeoComponent, GridComponent, TooltipComponent,
  LegendComponent, DataZoomComponent, ToolboxComponent, MarkAreaComponent, MarkLineComponent, MarkPointComponent,
  VisualMapComponent, BrushComponent, AxisPointerComponent, TitleComponent, GraphicComponent, LabelLayout, CanvasRenderer, SVGRenderer]);

export type ECharts = echarts.ECharts;
export { echarts };
