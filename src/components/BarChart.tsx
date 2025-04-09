import React, { useRef, useEffect } from 'react';
import * as d3 from 'd3';

interface DataPoint {
  label: string;
  value: number;
}

interface BarChartProps {
  data: DataPoint[];
  width?: number;
  height?: number;
  margin?: number;
  color?: string;
}

export const BarChart: React.FC<BarChartProps> = ({
  data,
  width = 600,
  height = 400,
  margin = 40,
  color = '#3b82f6'
}) => {
  const svgRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    if (!data || !svgRef.current) return;

    const svg = d3.select(svgRef.current);
    
    // Clear previous content
    svg.selectAll('*').remove();

    // Create scales
    const xScale = d3.scaleBand()
      .domain(data.map(d => d.label))
      .range([margin, width - margin])
      .padding(0.1);

    const yScale = d3.scaleLinear()
      .domain([0, d3.max(data, d => d.value) || 0])
      .range([height - margin, margin]);

    // Add axes
    const xAxis = d3.axisBottom(xScale);
    const yAxis = d3.axisLeft(yScale);

    svg.append('g')
      .attr('transform', `translate(0, ${height - margin})`)
      .call(xAxis);

    svg.append('g')
      .attr('transform', `translate(${margin}, 0)`)
      .call(yAxis);

    // Add bars with transitions
    svg.selectAll('rect')
      .data(data)
      .join('rect')
      .attr('x', d => xScale(d.label) || 0)
      .attr('y', height - margin)
      .attr('width', xScale.bandwidth())
      .attr('height', 0)
      .attr('fill', color)
      .transition()
      .duration(750)
      .attr('y', d => yScale(d.value))
      .attr('height', d => height - margin - yScale(d.value));

    // Add tooltips
    const tooltip = d3.select('body')
      .append('div')
      .attr('class', 'tooltip')
      .style('position', 'absolute')
      .style('background-color', 'white')
      .style('padding', '8px')
      .style('border-radius', '4px')
      .style('box-shadow', '0 2px 4px rgba(0,0,0,0.1)')
      .style('visibility', 'hidden');

    svg.selectAll('rect')
      .on('mouseover', (event, d: DataPoint) => {
        tooltip
          .style('visibility', 'visible')
          .html(`${d.label}: ${d.value}`)
          .style('left', `${event.pageX + 10}px`)
          .style('top', `${event.pageY - 10}px`);
      })
      .on('mouseout', () => {
        tooltip.style('visibility', 'hidden');
      });

  }, [data, width, height, margin, color]);

  return (
    <svg 
      ref={svgRef}
      width={width}
      height={height}
      style={{ maxWidth: '100%', height: 'auto' }}
    />
  );
}; 