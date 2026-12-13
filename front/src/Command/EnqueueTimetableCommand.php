<?php

namespace App\Command;

use App\Timetable\RunQueue;
use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputArgument;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;

#[AsCommand(name: 'app:timetable:enqueue', description: 'Queue a timetable run using a JSON configuration snapshot.')]
final class EnqueueTimetableCommand extends Command
{
    public function __construct(private readonly RunQueue $queue)
    {
        parent::__construct();
    }

    protected function configure(): void
    {
        $this->addArgument('config', InputArgument::REQUIRED, 'JSON configuration snapshot.');
    }

    protected function execute(InputInterface $input, OutputInterface $output): int
    {
        $file = $input->getArgument('config');
        if (!is_file($file) || !is_readable($file)) {
            $output->writeln('<error>Cannot read the configuration snapshot.</error>');

            return Command::INVALID;
        }
        $config = json_decode(file_get_contents($file), true, flags: JSON_THROW_ON_ERROR);
        if (!is_array($config)) {
            $output->writeln('<error>The configuration snapshot must be a JSON object.</error>');

            return Command::INVALID;
        }
        $output->writeln($this->queue->enqueue($config));

        return Command::SUCCESS;
    }
}
