import path from 'node:path';
import tailwind from '@tailwindcss/postcss';
import postcss from 'postcss';

const result = await postcss([tailwind()]).process(
  `@import "tailwindcss";
@source "${path.join(process.cwd(), 'src/components/dnd-kit-sortable-tree/ui/simple/SimpleTreeItemWrapper.tsx')}";
@source "${path.join(process.cwd(), 'src/components/outline-tree')}";`,
  { from: path.join(process.cwd(), 'src/app/globals.css') },
);

process.stdout.write(result.css);
