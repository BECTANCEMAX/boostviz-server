import React from 'react';
import {Composition} from 'remotion';
import {StemViz} from './StemViz';
import {loadData, resolveJob} from './data';
import type {Props} from './types';

export const RemotionRoot: React.FC = () => (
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
);
