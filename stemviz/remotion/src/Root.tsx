import React from 'react';
import {Composition} from 'remotion';
import {StemViz} from './StemViz';
import {RingBreaker} from './breaker/Breaker';
import {Quiz} from './quiz/Quiz';
import {loadData, resolveJob} from './data';
import type {Props} from './types';

const meta = async ({props}: {props: Props}) => {
  const job = await resolveJob(props.job);
  const data = await loadData(job);
  return {durationInFrames: data.durationInFrames, fps: data.fps, width: data.width, height: data.height, props: {job}};
};

export const RemotionRoot: React.FC = () => (
  <>
  <Composition
    id="StemViz"
    component={StemViz}
    width={1080}
    height={1920}
    fps={60}
    durationInFrames={60 * 32}
    defaultProps={{job: ''} satisfies Props}
    calculateMetadata={async ({props}) => {
      const job = await resolveJob(props.job);
      const data = await loadData(job);
      return {
        durationInFrames: data.durationInFrames,
        fps: data.fps,
        width: data.width,
        height: data.height,
        props: {job},
      };
    }}
  />
  {/* Template 2 : casse-anneaux avec compteur */}
  <Composition
    id="RingBreaker"
    component={RingBreaker}
    width={1080}
    height={1920}
    fps={60}
    durationInFrames={60 * 45}
    defaultProps={{job: ''} satisfies Props}
    calculateMetadata={meta}
  />
  {/* Template 3 : quiz « devine le son » */}
  <Composition
    id="Quiz"
    component={Quiz}
    width={1080}
    height={1920}
    fps={60}
    durationInFrames={60 * 40}
    defaultProps={{job: ''} satisfies Props}
    calculateMetadata={meta}
  />
  </>
);
